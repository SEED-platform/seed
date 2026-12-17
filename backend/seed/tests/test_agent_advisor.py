"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent.advisor import DEFAULT_SYSTEMS, NO_ELEMENTS_NOTE, NO_LIBRARY_NOTE, Advisor, balanced, build_profile
from seed.agent.documents import index_document
from seed.agent.llm import AgentLLMError
from seed.agent.measures import candidate_measures
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.models import Cycle, InventoryDocument, Measure, OrganizationAgent, Uniformat, User
from seed.models.property_measures import PropertyMeasure
from seed.test_helpers.fake import FakeElementFactory, FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.test_agent_knowledge import add_source
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


class RecordingLLM(FakeLLM):
    """A scripted model that also remembers how much it was allowed to write"""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.max_tokens = []

    def stream(self, messages, *, temperature=0.2, max_tokens=2000):
        self.max_tokens.append(max_tokens)
        yield from super().stream(messages, temperature=temperature, max_tokens=max_tokens)


class MeasureTests(SimpleTestCase):
    def test_candidates_are_the_catalogs_measures_without_repeats(self):
        measures = candidate_measures(["D5020", " D502002 ", "D5020", "", "  "])
        names = [measure.name for measure in measures]

        self.assertEqual(len(names), len(set(names)))
        self.assertIn("Retrofit with CFLs", names)
        self.assertTrue(all(measure.uniformat_code in {"D5020", "D502002"} for measure in measures))
        # the first code's measures come first
        self.assertEqual(measures[0].uniformat_code, "D5020")

    def test_a_limit_keeps_every_system_in_view(self):
        measures = candidate_measures(["D3030", "D5020", "B3010"])

        shown = balanced(measures, 9)

        self.assertEqual(len(shown), 9)
        self.assertEqual({measure.uniformat_code for measure in shown}, {"D3030", "D5020", "B3010"})
        self.assertEqual([measure.uniformat_code for measure in shown[:3]], ["D3030", "D5020", "B3010"])
        self.assertEqual(len(balanced(measures, 1000)), len(measures))

    def test_a_code_the_catalog_does_not_know_has_no_candidates(self):
        self.assertEqual(candidate_measures(["Z9999"]), [])


class AdvisorTestCase(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.root_view = self.add_view("Root Tower", self.org.root)
        self.child_view = self.add_view("Child Annex", self.child_level_instance)

    def add_view(self, name, access_level_instance, organization=None, **state):
        organization = organization or self.org
        prprty = FakePropertyFactory(organization=organization).get_property(access_level_instance=access_level_instance)
        values = {"property_name": name, "site_eui": 150, "property_type": "Office", **state}
        state = FakePropertyStateFactory(organization=organization).get_property_state(**values)
        return FakePropertyViewFactory(organization=organization).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def add_element(self, view, code, **values):
        factory = FakeElementFactory(organization=view.property.organization)
        return factory.get_element(property=view.property, code=Uniformat.objects.get(code=code), **values)

    def add_systems(self, view):
        self.add_element(view, "D5020", description="LED fixtures", remaining_service_life=10, installation_date=date(2015, 1, 1))
        self.add_element(
            view, "D3030", description="Chiller 1", remaining_service_life=2, installation_date=date(2004, 6, 1), condition_index=35
        )
        self.add_element(
            view,
            "B3010",
            description="Roof",
            remaining_service_life=None,
            installation_date=None,
            condition_index=None,
            replacement_cost=None,
        )


class ProfileTests(AdvisorTestCase):
    def test_systems_with_the_least_remaining_life_come_first(self):
        self.add_systems(self.root_view)

        profile = build_profile(self.root_view)

        self.assertEqual(profile.codes, ["D3030", "D5020", "B3010"])
        self.assertFalse(profile.assumed_systems)
        self.assertEqual(profile.labels["D3030"], "Cooling generating systems")
        chiller = profile.components[0]
        self.assertEqual(
            chiller.line(),
            "- D3030 Cooling generating systems (Chiller 1): installed 2004-06-01, remaining service life 2 years, condition index 35 (of 100), replacement cost $1,000",
        )
        self.assertEqual(profile.components[-1].line(), "- B3010 Roof coverings (Roof): no condition data")

    def test_a_property_without_elements_gets_the_systems_of_a_typical_building_and_says_so(self):
        profile = build_profile(self.root_view)

        self.assertTrue(profile.assumed_systems)
        self.assertEqual(profile.codes, [code for code, _ in DEFAULT_SYSTEMS])
        self.assertIn("Building elements (Uniformat-coded systems and equipment)", profile.missing)

    def test_what_is_missing_is_named(self):
        view = self.add_view("Bare", self.org.root, gross_floor_area=None, year_built=None, city=None)

        profile = build_profile(view)

        self.assertIn("Gross floor area", profile.missing)
        self.assertIn("Year built", profile.missing)
        self.assertIn("City", profile.missing)
        self.assertNotIn("Property type", profile.missing)
        self.assertIn("Energy meter data", profile.missing)
        self.assertIn("Documents such as an energy audit", profile.missing)

    def test_measures_already_recorded_are_listed(self):
        measure = Measure.objects.create(
            organization=self.org, name="install_led", display_name="Install LED", category="lighting", category_display_name="Lighting"
        )
        PropertyMeasure.objects.create(
            measure=measure,
            property_measure_name="Install LED",
            property_state=self.root_view.state,
            implementation_status=PropertyMeasure.MEASURE_COMPLETED,
        )

        self.assertEqual(build_profile(self.root_view).recorded_measures, ["Install LED (Completed)"])


class AdvisorWorkflowTests(AdvisorTestCase):
    def advise(self, view=None, llm=None, **kwargs):
        llm = llm or FakeLLM(tokens=("1. **Replace chiller** ", "[1]."))
        events = list(Advisor(llm).advise(view or self.root_view, **kwargs))
        return events, llm

    def test_the_report_is_built_from_the_buildings_systems_and_the_catalog(self):
        self.add_systems(self.root_view)

        events, llm = self.advise()

        self.assertEqual(events[-1]["type"], "done")
        kinds = [event["type"] for event in events]
        self.assertLess(kinds.index("advisor"), kinds.index("sources"))
        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertEqual((advisor["mode"], advisor["assumed_systems"]), ("summary", False))
        self.assertEqual([component["code"] for component in advisor["components"]], ["D3030", "D5020", "B3010"])
        self.assertEqual(advisor["candidates"][0]["uniformat_code"], "D3030")
        self.assertIn("Replace chiller", [candidate["name"] for candidate in advisor["candidates"]])

        prompt = llm.stream_calls[0][1]["content"]
        self.assertIn("[1] Property record in SEED", prompt)
        self.assertIn("D3030 Cooling generating systems (Chiller 1): installed 2004-06-01, remaining service life 2 years", prompt)
        self.assertIn("Replace chiller (", prompt)
        self.assertNotIn("Action plan", llm.stream_calls[0][0]["content"])

        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertTrue(text.startswith("1. **Replace chiller** [1]."))
        # the catalog and the gaps are listed by SEED, whatever the model wrote
        self.assertIn("## Candidate measures from the ESTCP TKBL", text)
        self.assertIn("**Cooling generating systems**", text)
        self.assertIn("## Data that would sharpen this", text)
        self.assertIn("- Energy meter data", text)

    def test_credentials_stored_with_the_building_are_masked_in_the_prompt(self):
        self.add_element(
            self.root_view,
            "D3030",
            description="Chiller 1 password = hunter2hunter2",
            remaining_service_life=2,
            installation_date=date(2004, 6, 1),
        )

        _, llm = self.advise()

        prompt = llm.stream_calls[0][1]["content"]
        self.assertIn("Chiller 1", prompt)
        self.assertIn("[REDACTED]", prompt)
        self.assertNotIn("hunter2hunter2", prompt)

    def test_the_assumed_systems_are_flagged_to_the_user_and_the_model(self):
        events, llm = self.advise()

        self.assertIn({"type": "status", "text": NO_ELEMENTS_NOTE}, events)
        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertTrue(advisor["assumed_systems"])
        self.assertEqual(len(advisor["components"]), 0)
        self.assertIn("None recorded in SEED. " + NO_ELEMENTS_NOTE, llm.stream_calls[0][1]["content"])

    def test_the_detail_version_asks_for_the_calculations_and_an_action_plan(self):
        llm = RecordingLLM()
        events, _ = self.advise(llm=llm, detail=True)

        system = llm.stream_calls[0][0]["content"]
        self.assertIn("Action plan", system)
        self.assertIn("NEVER invent", system)
        self.assertNotIn("{today}", system)
        self.assertEqual(next(event for event in events if event["type"] == "advisor")["mode"], "detail")
        self.assertGreater(llm.max_tokens[0], 2000)

    def test_reference_manuals_are_cited_as_numbered_sources(self):
        add_source(
            self.org,
            "NYS TRM",
            "Lighting retrofit savings use the hours of use and the lighting power density.\n\nChillers need a part-load curve.",
        )

        events, llm = self.advise()

        sources = next(event for event in events if event["type"] == "sources")["sources"]
        self.assertEqual([source["kind"] for source in sources][:2], ["property", "reference"])
        self.assertIn("NYS TRM", sources[1]["title"])
        self.assertIn("[2] Reference: NYS TRM", llm.stream_calls[0][1]["content"])
        self.assertNotIn({"type": "status", "text": NO_LIBRARY_NOTE}, events)

    def test_without_a_manual_the_user_is_told_to_add_one(self):
        events, _ = self.advise()

        self.assertIn({"type": "status", "text": NO_LIBRARY_NOTE}, events)

    def test_the_reference_library_can_be_switched_off(self):
        add_source(self.org, "NYS TRM", "Lighting retrofit savings use the hours of use.")
        agent = OrganizationAgent.for_organization(self.org)
        agent.use_reference_library = False
        agent.save()

        events, llm = self.advise()

        self.assertNotIn("Reference:", llm.stream_calls[0][1]["content"])
        self.assertIn({"type": "status", "text": NO_LIBRARY_NOTE}, events)

    def test_another_organizations_library_is_never_read(self):
        other_user = User.objects.create_user("other-owner@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "other-org")
        add_source(other_org, "Secret TRM", "Lighting retrofit savings in the secret manual use hours of use and chillers.")

        events, llm = self.advise()

        self.assertNotIn("Secret", json.dumps(events))
        self.assertNotIn("Secret", json.dumps(llm.stream_calls))

    def test_the_documents_of_the_property_are_read_too(self):
        document = InventoryDocument.objects.create(
            property=self.root_view.property,
            filename="audit.idf",
            file_type=InventoryDocument.IDF,
            file=SimpleUploadedFile(
                "audit.idf", b"The chiller is a 175 ton centrifugal unit from 2004 and the lighting is T8 fluorescent."
            ),
        )
        index_document(document, FakeLLM())

        events, llm = self.advise()

        sources = next(event for event in events if event["type"] == "sources")["sources"]
        self.assertIn("document", [source["kind"] for source in sources])
        self.assertIn("audit.idf", llm.stream_calls[0][1]["content"])
        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertNotIn("Documents such as an energy audit", advisor["missing"])

    def test_an_unreachable_model_server_is_reported_not_raised(self):
        events, _ = self.advise(llm=FakeLLM(stream_error=AgentLLMError("model server is down")))

        self.assertEqual(events[-1], {"type": "error", "message": "model server is down"})


@override_settings(SEED_AGENT_ENABLED=True)
class AdvisorViewTests(AdvisorTestCase):
    def setUp(self):
        super().setUp()
        self.llm = FakeLLM(tokens=("A report ", "[1]."))
        patcher = mock.patch("seed.agent.advisor.AgentLLM", return_value=self.llm)
        patcher.start()
        self.addCleanup(patcher.stop)

    def url(self, organization=None, view=None):
        view = view or self.root_view
        return (
            reverse("api:v4:agent-advise-property", kwargs={"property_view_id": view.id})
            + f"?organization_id={(organization or self.org).id}"
        )

    def post(self, data=None, **kwargs):
        return self.client.post(self.url(**kwargs), data=json.dumps(data or {}), content_type="application/json")

    def test_the_report_streams_as_ndjson(self):
        response = self.post()

        self.assertEqual((response.status_code, response["Content-Type"]), (200, "application/x-ndjson"))
        events = read_events(response)
        self.assertEqual(events[-1]["type"], "done")
        self.assertIn("advisor", [event["type"] for event in events])
        self.assertTrue("".join(event["text"] for event in events if event["type"] == "token").startswith("A report [1]."))
        self.assertNotIn("Action plan", self.llm.stream_calls[0][0]["content"])

    def test_the_detail_flag_must_be_a_json_boolean(self):
        read_events(self.post({"detail": True}))
        read_events(self.post({"detail": "true"}))

        self.assertIn("Action plan", self.llm.stream_calls[0][0]["content"])
        self.assertNotIn("Action plan", self.llm.stream_calls[1][0]["content"])

    def test_it_is_not_found_when_the_agent_is_off(self):
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertEqual(self.post().status_code, 404)
        agent = OrganizationAgent.for_organization(self.org)
        agent.enabled = False
        agent.save()
        self.assertEqual(self.post().status_code, 404)
        self.assertEqual(self.llm.stream_calls, [])

    def test_an_unknown_property_is_not_found(self):
        response = self.client.post(
            reverse("api:v4:agent-advise-property", kwargs={"property_view_id": 999999}) + f"?organization_id={self.org.id}",
            data="{}",
            content_type="application/json",
        )

        self.assertIn(response.status_code, (403, 404))

    def test_a_viewer_can_ask_for_advice(self):
        viewer = User.objects.create_user("viewer@demo.com", password="test_pass")
        self.org.add_member(viewer, self.org.root.id, ROLE_VIEWER)
        self.client.login(username="viewer@demo.com", password="test_pass")

        self.assertEqual(self.post().status_code, 200)

    def test_a_member_of_a_sibling_access_level_is_denied(self):
        self.login_as_child_member()

        response = self.post(view=self.root_view)

        self.assertIn(response.status_code, (403, 404))
        self.assertEqual(self.llm.stream_calls, [])
        self.assertEqual(self.post(view=self.child_view).status_code, 200)

    def test_another_organizations_users_are_denied(self):
        outsider = User.objects.create_user("outsider@demo.com", password="test_pass")
        other_org, _, _ = create_organization(outsider, "outsider-org")
        self.client.login(username="outsider@demo.com", password="test_pass")

        for organization in (other_org, self.org):
            self.assertIn(self.post(organization=organization).status_code, (403, 404))
        self.assertEqual(self.llm.stream_calls, [])

    def test_it_requires_login(self):
        self.client.logout()

        self.assertIn(self.post().status_code, (401, 403))
