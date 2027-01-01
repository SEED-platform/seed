"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date, timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent import evidence
from seed.agent.advisor import (
    DEFAULT_SYSTEMS,
    NO_ELEMENTS_NOTE,
    NO_LIBRARY_NOTE,
    NO_REFERENCE_SOURCES,
    PROMPT_MEASURES,
    Advisor,
    Profile,
    balanced,
    build_profile,
    search_text,
)
from seed.agent.documents import index_document
from seed.agent.llm import AgentLLMError
from seed.agent.measures import candidate_measures
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.models import (
    Analysis,
    AnalysisPropertyView,
    Cycle,
    InventoryDocument,
    Measure,
    Meter,
    MeterReading,
    OrganizationAgent,
    PropertyState,
    PropertyView,
    Uniformat,
    User,
)
from seed.models.property_measures import PropertyMeasure
from seed.test_helpers.fake import FakeElementFactory, FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, monthly, read_events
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

    def test_a_detailed_code_without_measures_gets_those_of_its_system(self):
        system = candidate_measures(["D3020"])
        detailed = candidate_measures(["D302002"])

        self.assertEqual([measure.name for measure in detailed], [measure.name for measure in system])
        self.assertEqual({measure.uniformat_code for measure in detailed}, {"D302002"})
        # one with measures of its own keeps to them
        self.assertLess(len(candidate_measures(["D502002"])), len(candidate_measures(["D5020"])))

    def test_led_lighting_is_offered_before_older_lamps(self):
        shown = [measure.name for measure in balanced(candidate_measures(code for code, _ in DEFAULT_SYSTEMS), PROMPT_MEASURES)]

        self.assertIn("Retrofit with light emitting diode technologies", shown)
        for name in ("Retrofit with CFLs", "Retrofit with T-5", "Other", "Clean and/or repair"):
            self.assertNotIn(name, shown)
        # nothing is dropped where there is room for all
        self.assertIn("Retrofit with CFLs", [measure.name for measure in balanced(candidate_measures(["D5020"]), PROMPT_MEASURES)])

    def test_the_searches_are_about_more_than_the_first_system(self):
        codes = ["B2010", "D3020", "D5020"]
        measures = candidate_measures(codes)

        _, queries = search_text(Profile(codes=codes), measures)

        first_of_each = [next(m.name for m in balanced(measures, 3) if m.uniformat_code == code) for code in codes]
        self.assertEqual(queries[1:], [f"{name} savings" for name in first_of_each])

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

    def test_without_a_manual_the_model_is_told_there_is_none_and_made_up_citations_are_flagged(self):
        llm = FakeLLM(tokens=("TRM [3] states 0.25 therms/ft² ", "[1]."))
        events, _ = self.advise(llm=llm, detail=True)

        prompt = llm.stream_calls[0][1]["content"]
        self.assertIn("Sources (Only source [1] exists):", prompt)
        self.assertIn("Only source [1] exists: cite no other number.", prompt)
        self.assertIn(NO_REFERENCE_SOURCES, prompt)
        self.assertNotIn("like [2]", prompt)
        text = "".join(event["text"] for event in events if event["type"] == "token")
        warning = "**Unsupported citations:** this answer cites source 3, but the agent was given only source 1."
        self.assertIn(warning, text)
        # right after the model's text, before the sections SEED adds
        self.assertLess(text.index(warning), text.index("## Candidate measures"))

    def test_an_answer_that_cites_only_its_sources_has_no_warning(self):
        add_source(self.org, "NYS TRM", "Lighting retrofit savings use the hours of use and the lighting power density.")
        llm = FakeLLM(tokens=("Use the hours of use [2]", " and the floor area [1]."))

        events, _ = self.advise(llm=llm)

        prompt = llm.stream_calls[0][1]["content"]
        self.assertIn("Only sources [1] to [2] exist: cite no other number.", prompt)
        self.assertNotIn(NO_REFERENCE_SOURCES, prompt)
        self.assertNotIn("Unsupported citations", "".join(event["text"] for event in events if event["type"] == "token"))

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


class EvidenceTests(AdvisorTestCase):
    """The property's meter readings and its latest BETTER analysis, as sources the advisor cites"""

    def add_meter(self, view, meter_type, year, amounts):
        meter = Meter.objects.create(property=view.property, type=meter_type, source=Meter.PORTFOLIO_MANAGER)
        for start, end, kbtu in monthly(year, amounts):
            MeterReading.objects.create(
                meter=meter, start_time=start, end_time=end, reading=kbtu, source_unit="kBtu (thousand Btu)", conversion_factor=1
            )
        return meter

    def add_better(self, view, results, *, name="BETTER 2023", status=Analysis.COMPLETED, finished=None, level=None):
        analysis = Analysis.objects.create(
            name=name,
            service=Analysis.BETTER,
            status=status,
            organization=self.org,
            access_level_instance=level or self.org.root,
            end_time=finished or timezone.now(),
        )
        state = FakePropertyStateFactory(organization=self.org).get_property_state()
        AnalysisPropertyView.objects.create(
            analysis=analysis, property=view.property, cycle=self.cycle, property_state=state, parsed_results=results
        )
        return analysis

    BETTER_RESULTS = {
        "assessment": {
            "ee_measures": ["REDUCE_LIGHTING_LOAD", "DECREASE_HEATING_SETPOINTS", "OTHER_AREAS"],
            "assessment_results": {
                "assessment_energy_use": {
                    "energy_savings_combined": 120000.0,
                    "energy_savings_e": 80000.0,
                    "energy_savings_f": 40000.0,
                    "cost_savings_combined": 9500.0,
                    "cost_savings_e": 8000.0,
                    "cost_savings_f": 1500.0,
                    "ghg_reductions_combined": 42000.0,
                    "valid_model_e": True,
                    "valid_model_f": False,
                }
            },
        },
        "inverse_model": {"ELECTRICITY": {"r2": 0.91}, "FOSSIL_FUEL": {"r2": 0.42}},
    }

    def test_meter_readings_are_summed_by_fuel_and_month(self):
        electric = {month: 1000 + (500 if month in (6, 7, 8) else 0) for month in range(1, 13)}
        gas = {month: 3000 if month in (1, 2, 12) else 200 for month in range(1, 13)}
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2023, electric)
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2023, gas)
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2022, {1: 5000})
        PropertyState.objects.filter(pk=self.root_view.state_id).update(gross_floor_area=10000)

        passage = evidence.meter_passage(PropertyView.objects.get(pk=self.root_view.pk))

        assert passage is not None
        self.assertEqual((passage.title, passage.kind), ("Meter readings in SEED", "meters"))
        text = passage.text
        self.assertIn("12 months of readings, Jan 2023 to Dec 2023", text)
        self.assertIn("Electric - Grid: 13,500 kBtu (56%); Natural Gas: 10,800 kBtu (44%); all fuels: 24,300 kBtu.", text)
        self.assertIn("Metered site EUI over these 12 months: 2.4 kBtu/ft²/year", text)
        self.assertIn("Winter (Dec to Feb) months, kBtu: Electric - Grid 3,000, Natural Gas 9,000.", text)
        self.assertIn("Summer (Jun to Aug) months, kBtu: Electric - Grid 4,500, Natural Gas 600.", text)
        self.assertIn("Jul 2023 | 1,500 | 200 | 1,700", text)
        self.assertIn("Earlier calendar years, all fuels: 2022: 5,000 kBtu over 1 months.", text)

    def test_a_fuel_without_readings_is_said_to_be_missing_and_not_zero(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2023, dict.fromkeys(range(1, 13), 1000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2023, dict.fromkeys(range(1, 7), 2000))
        PropertyState.objects.filter(pk=self.root_view.state_id).update(gross_floor_area=10000)

        passage = evidence.meter_passage(PropertyView.objects.get(pk=self.root_view.pk))

        assert passage is not None
        self.assertNotIn("site EUI over these", passage.text)
        self.assertIn("Natural Gas has complete readings for only 6 of these 12 months", passage.text)
        self.assertNotIn("Electric - Grid has complete", passage.text)
        self.assertIn("Jun 2023 | 1,000 | 2,000 | 3,000", passage.text)
        self.assertIn("Jul 2023 (incomplete readings) | 1,000 | - | 1,000", passage.text)

    def meter_text(self):
        PropertyState.objects.filter(pk=self.root_view.state_id).update(gross_floor_area=10000)
        passage = evidence.meter_passage(PropertyView.objects.get(pk=self.root_view.pk))
        assert passage is not None
        return passage.text

    def test_a_fuel_whose_readings_stopped_the_year_before_is_not_forgotten(self):
        for year in (2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2022, dict.fromkeys(range(1, 13), 3000))

        text = self.meter_text()

        self.assertNotIn("site EUI over these", text)
        self.assertIn("Natural Gas had readings in the year before but has none in these 12 months", text)

    def test_an_earlier_year_that_lacks_a_fuel_is_said_to_be_too_low(self):
        for year in (2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2022, {1: 3000})
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2023, dict.fromkeys(range(1, 13), 3000))

        text = self.meter_text()

        self.assertIn("2022: 15,000 kBtu over 12 months (too low: some months lack readings of Natural Gas).", text)
        self.assertIn("site EUI over these 12 months: 4.8", text)

    def test_a_fuel_missing_from_a_whole_earlier_year_is_said(self):
        for year in (2020, 2021, 2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))
        for year in (2020, 2023):
            self.add_meter(self.root_view, Meter.NATURAL_GAS, year, dict.fromkeys(range(1, 13), 3000))

        text = self.meter_text()

        missing = "12,000 kBtu over 12 months (no readings of Natural Gas, which has them in an earlier year: no longer used, or too low)"
        self.assertIn(f"2022: {missing}; 2021: {missing}; 2020: 48,000 kBtu over 12 months.", text)

    def test_a_fuel_that_came_later_is_not_missing_from_the_years_before(self):
        for year in (2021, 2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2023, dict.fromkeys(range(1, 13), 3000))

        self.assertIn("2022: 12,000 kBtu over 12 months; 2021: 12,000 kBtu over 12 months.", self.meter_text())

    def test_electricity_that_was_relabeled_is_not_missing_from_an_earlier_year(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_UNKNOWN, 2021, dict.fromkeys(range(1, 13), 1000))
        for year in (2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))

        self.assertIn("2022: 12,000 kBtu over 12 months; 2021: 12,000 kBtu over 12 months.", self.meter_text())

    def test_the_year_ends_before_the_months_whose_bills_have_not_all_come(self):
        for year in (2022, 2023):
            self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, year, dict.fromkeys(range(1, 13), 1000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2022, dict.fromkeys(range(1, 13), 3000))
        self.add_meter(self.root_view, Meter.NATURAL_GAS, 2023, dict.fromkeys(range(1, 12), 3000))

        text = self.meter_text()

        self.assertIn("12 months of readings, Dec 2022 to Nov 2023", text)
        self.assertIn("site EUI over these 12 months: 4.8", text)
        self.assertIn("Readings after Nov 2023 are left out", text)

    def test_electricity_that_is_relabeled_is_one_fuel(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_UNKNOWN, 2023, dict.fromkeys(range(1, 7), 1000))
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2023, dict.fromkeys(range(7, 13), 1000))

        text = self.meter_text()

        self.assertIn("site EUI over these 12 months: 1.2", text)
        self.assertNotIn("incomplete", text)

    def test_a_site_eui_is_of_twelve_months_in_a_row(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2021, dict.fromkeys(range(1, 7), 1000))
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2023, dict.fromkeys(range(7, 13), 1000))
        PropertyState.objects.filter(pk=self.root_view.state_id).update(gross_floor_area=10000)

        passage = evidence.meter_passage(PropertyView.objects.get(pk=self.root_view.pk))

        assert passage is not None
        self.assertNotIn("site EUI", passage.text)
        self.assertIn("6 months of readings, Jul 2023 to Dec 2023", passage.text)
        self.assertIn("2021: 6,000 kBtu over 6 months", passage.text)

    def test_a_property_without_meters_has_no_meter_source(self):
        self.assertIsNone(evidence.meter_passage(self.root_view))

    def test_the_latest_completed_better_analysis_is_summarized(self):
        self.add_better(
            self.root_view,
            {"assessment": {"ee_measures": ["ADD_FIX_ECONOMIZERS"]}},
            name="Old",
            finished=timezone.now() - timedelta(days=30),
        )
        self.add_better(self.root_view, self.BETTER_RESULTS, name="Latest")
        self.add_better(self.root_view, {"assessment": {"ee_measures": ["ADD_FIX_ECONOMIZERS"]}}, name="Failed", status=Analysis.FAILED)

        passage = evidence.better_passage(self.root_view)

        assert passage is not None
        self.assertEqual((passage.title, passage.kind), ("BETTER analysis: Latest", "analysis"))
        text = passage.text
        self.assertIn("Measures BETTER recommends: Reduce lighting load; Decrease heating setpoints.", text)
        self.assertIn("Potential energy savings: 120,000.00 kWh.", text)
        self.assertIn("Potential electricity cost savings: 8,000.00 USD.", text)
        self.assertIn("Potential GHG emissions reduction: 42.00 MtCO2e.", text)
        # the fuel model is not valid, so its savings are left out, as SEED leaves them out of the record
        self.assertNotIn("Potential fuel savings", text)
        self.assertIn("Change-point model of electricity use: valid (R² 0.91).", text)
        self.assertIn("Change-point model of fossil fuel use: not valid, so its savings are left out (R² 0.42).", text)
        self.assertNotIn("Economizers", text)

    def test_measures_in_the_older_form_of_better_results_are_read_too(self):
        self.add_better(self.root_view, {"assessment": {"ee_measures": {"REDUCE_PLUG_LOADS": True, "ADD_FIX_ECONOMIZERS": False}}})
        passage = evidence.better_passage(self.root_view)
        assert passage is not None
        self.assertIn("Measures BETTER recommends: Reduce plug loads.", passage.text)

    @override_settings(SEED_AGENT_ENABLED=True)
    def test_an_analysis_from_above_the_users_access_level_is_never_shown(self):
        """As on the property's page: an ancestor's portfolio analysis is for those who may see that portfolio"""
        self.add_better(self.child_view, self.BETTER_RESULTS, name="Whole portfolio")
        llm = FakeLLM(chat_replies=["the savings"] * 8)
        asked = (("ask-property", {"question": "What are the savings?"}), ("advise-property", {}))

        def titles(name, data):
            url = reverse(f"api:v4:agent-{name}", kwargs={"property_view_id": self.child_view.id}) + f"?organization_id={self.org.id}"
            events = read_events(self.client.post(url, data=json.dumps(data), content_type="application/json"))
            self.assertIn("done", [event["type"] for event in events])
            return json.dumps([event["sources"] for event in events if event["type"] == "sources"])

        with (
            mock.patch("seed.agent.property_agent.AgentLLM", return_value=llm),
            mock.patch("seed.agent.advisor.AgentLLM", return_value=llm),
        ):
            for name, data in asked:
                with self.subTest(endpoint=name, user="root"):
                    self.assertIn("Whole portfolio", titles(name, data))
            self.login_as_child_member()
            for name, data in asked:
                with self.subTest(endpoint=name, user="child"):
                    self.assertNotIn("Whole portfolio", titles(name, data))
            self.add_better(self.child_view, self.BETTER_RESULTS, name="Own analysis", level=self.child_level_instance)
            for name, data in asked:
                with self.subTest(endpoint=name, user="child", analysis="own"):
                    self.assertIn("Own analysis", titles(name, data))
        # unless told whose question it is, only what everyone who may see the property may see is used
        passage = evidence.better_passage(self.child_view)
        assert passage is not None
        self.assertIn("Own analysis", passage.title)

    def test_another_propertys_analysis_is_not_used(self):
        self.add_better(self.child_view, self.BETTER_RESULTS)
        self.assertIsNone(evidence.better_passage(self.root_view))

    def test_the_advisor_cites_the_meters_and_better_before_the_documents(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, 2023, dict.fromkeys(range(1, 13), 1000))
        self.add_better(self.root_view, self.BETTER_RESULTS)
        llm = FakeLLM(tokens=("Reduce lighting load: BETTER finds 120,000 kWh [3] ", "[2]."))

        events = list(Advisor(llm).advise(self.root_view))

        sources = next(event for event in events if event["type"] == "sources")["sources"]
        self.assertEqual([(source["n"], source["kind"]) for source in sources][:3], [(1, "property"), (2, "meters"), (3, "analysis")])
        self.assertIn({"type": "status", "text": "Using Meter readings in SEED and BETTER analysis: BETTER 2023"}, events)
        prompt = llm.stream_calls[0][1]["content"]
        self.assertIn("[2] Meter readings in SEED", prompt)
        self.assertIn("[3] BETTER analysis: BETTER 2023", prompt)
        self.assertIn("BETTER analysis", llm.stream_calls[0][0]["content"])
        self.assertNotIn("Unsupported citations", "".join(event["text"] for event in events if event["type"] == "token"))


@override_settings(SEED_AGENT_ENABLED=True)
class AdvisorFollowUpTests(AdvisorTestCase):
    REPLY = (
        "measures | What would replacing the chiller save in this building?\n"
        "record | What is the gross floor area?\n"
        "documents | What does the audit say about the chiller?"
    )

    def test_questions_about_the_measures_follow_the_report(self):
        self.add_systems(self.root_view)
        llm = FakeLLM(chat_replies=[self.REPLY], tokens=("1. **Replace chiller** ", "[1]."))

        events = list(Advisor(llm).advise(self.root_view, suggest=True))

        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[-2:], ["done", "suggestions"])
        # no documents were read, so a question about one is not offered
        self.assertEqual(
            events[-1]["questions"],
            ["What would replacing the chiller save in this building?", "What is the gross floor area?"],
        )
        system, prompt = llm.chat_calls[-1]
        self.assertIn("measures: one of the measures the answer recommended", system["content"])
        self.assertIn("Question asked: Recommend energy efficiency measures\n", prompt["content"])
        self.assertIn("Replace chiller", prompt["content"])

    def test_the_detailed_report_is_named_as_such(self):
        self.add_systems(self.root_view)
        llm = FakeLLM(chat_replies=[self.REPLY])

        list(Advisor(llm).advise(self.root_view, detail=True, suggest=True))

        self.assertIn("Question asked: Recommend energy efficiency measures (detailed engineering)", llm.chat_calls[-1][1]["content"])

    def test_without_suggest_there_is_no_extra_call(self):
        self.add_systems(self.root_view)
        llm = FakeLLM(chat_replies=[self.REPLY])

        events = list(Advisor(llm).advise(self.root_view))

        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(llm.chat_calls, [])

    def test_the_endpoint_suggests_unless_told_not_to(self):
        self.add_systems(self.root_view)
        url = reverse("api:v4:agent-advise-property", kwargs={"property_view_id": self.root_view.id}) + f"?organization_id={self.org.id}"
        for body, expected in (({}, True), ({"suggest": False}, False)):
            llm = FakeLLM(chat_replies=[self.REPLY])
            with mock.patch("seed.agent.advisor.AgentLLM", return_value=llm):
                events = read_events(self.client.post(url, data=json.dumps(body), content_type="application/json"))
            self.assertEqual(events[-1]["type"] == "suggestions", expected, body)
