"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What an organization's owner sees of the map of questions the SEED Agent is built and tested against: the questions about the
portfolio and those about one building, by topic, with what each needs of the organization's data
"""

import json
from unittest import mock

from django.test import SimpleTestCase, override_settings

from seed.agent import question_map
from seed.agent.catalog import Catalog, Edge, Question, Topic
from seed.models import Meter
from seed.tests.test_agent_admin import AgentAdminTestCase


def ask(id_, text, **fields):
    agent = "inventory" if id_.startswith("inv.") else "property"
    return Question(
        id=id_, agent=agent, topic=id_.split(".")[1], text=text, intent="filter" if agent == "inventory" else "record", **fields
    )


def small_catalog() -> Catalog:
    return Catalog(
        topics={
            "sizes": Topic("sizes", "inventory", "Sizes", "How big the buildings are", "inventory-sizes.yaml"),
            "energy": Topic("energy", "inventory", "Energy", "", "inventory-energy.yaml"),
            "files": Topic("files", "property", "Files", "What a building's files say", "property-files.yaml"),
            "empty": Topic("empty", "property", "Nothing", "", "property-empty.yaml"),
        },
        questions=[
            ask("inv.sizes.large", "Which buildings are large?", requires=("column:gross_floor_area",)),
            ask("inv.sizes.generated", "Which buildings are over 5,000 sqft?", requires=("column:gross_floor_area",), source="generated"),
            ask("inv.sizes.rejected", "Which buildings are round?", status="rejected"),
            ask(
                "inv.energy.summer",
                "Which buildings use a lot in summer?",
                requires=("meters", "column:site_eui"),
                leads_to=(Edge("inv.sizes.large", "Compare with size"), Edge("inv.sizes.rejected", "Not shown")),
            ),
            ask("inv.energy.hourly", "Which buildings peak at night?", support="planned", requires=("meters",), notes="Needs hourly data"),
            ask("inv.energy.partial", "Which buildings use most in winter?", support="partial", notes="Only whole months", reviewer="Ann"),
            ask("prop.files.age", "How old is the roof?", requires=("documents",)),
        ],
    )


class QuestionMapTests(SimpleTestCase):
    def mapped(self, facts=("column:gross_floor_area",), catalog=None):
        with mock.patch.object(question_map, "facts_of", return_value=set(facts)):
            return question_map.question_map(object(), catalog or small_catalog())

    def scope(self, agent, **kwargs):
        return next(scope for scope in self.mapped(**kwargs)["scopes"] if scope["agent"] == agent)

    def question(self, id_, **kwargs):
        return next(
            item
            for scope in self.mapped(**kwargs)["scopes"]
            for topic in scope["topics"]
            for item in topic["questions"]
            if item["id"] == id_
        )

    def test_the_questions_about_the_portfolio_and_those_about_one_building_are_apart(self):
        scopes = self.mapped()["scopes"]

        self.assertEqual([scope["agent"] for scope in scopes], ["inventory", "property"])
        self.assertEqual([topic["id"] for topic in scopes[0]["topics"]], ["sizes", "energy"])
        self.assertEqual([topic["id"] for topic in scopes[1]["topics"]], ["files"])  # a topic without questions is not shown
        self.assertEqual({q["id"][:3] for t in scopes[0]["topics"] for q in t["questions"]}, {"inv"})
        self.assertEqual({q["id"][:5] for t in scopes[1]["topics"] for q in t["questions"]}, {"prop."})

    def test_a_topic_says_what_it_is_about_and_puts_what_a_person_wrote_first(self):
        sizes = self.scope("inventory")["topics"][0]

        self.assertEqual((sizes["title"], sizes["summary"]), ("Sizes", "How big the buildings are"))
        self.assertEqual([q["id"] for q in sizes["questions"]], ["inv.sizes.large", "inv.sizes.generated"])
        self.assertEqual([q["source"] for q in sizes["questions"]], ["curated", "generated"])

    def test_a_question_the_data_supports_is_available_and_one_that_it_lacks_data_for_says_what(self):
        self.assertEqual(self.question("inv.sizes.large")["state"], "available")
        self.assertEqual(self.question("inv.sizes.large", facts=())["missing"], ["column:gross_floor_area"])

        summer = self.question("inv.energy.summer", facts=("meters",))
        self.assertEqual(
            (summer["state"], summer["missing"], summer["requires"]), ("needs_data", ["column:site_eui"], ["meters", "column:site_eui"])
        )
        self.assertEqual(self.question("inv.energy.summer", facts=("meters", "column:site_eui"))["missing"], [])

    def test_a_question_that_is_not_built_yet_is_planned_whatever_the_data_is(self):
        for facts in ((), ("meters",)):
            hourly = self.question("inv.energy.hourly", facts=facts)
            self.assertEqual((hourly["state"], hourly["missing"], hourly["notes"]), ("planned", [], "Needs hourly data"))

    def test_only_a_caveat_or_what_is_missing_is_explained_and_nothing_a_reviewer_wrote_about_who_is_shown(self):
        partial = self.question("inv.energy.partial")
        self.assertEqual((partial["state"], partial["notes"]), ("available", "Only whole months"))
        self.assertEqual(self.question("inv.sizes.large")["notes"], "")
        self.assertNotIn("Ann", json.dumps(self.mapped()))
        self.assertTrue({"reviewer", "reviewed", "status", "expected"}.isdisjoint(partial))

    def test_a_rejected_question_is_not_shown_or_led_to(self):
        shown = {q["id"] for scope in self.mapped()["scopes"] for t in scope["topics"] for q in t["questions"]}
        self.assertNotIn("inv.sizes.rejected", shown)

        summer = self.question("inv.energy.summer")
        self.assertEqual(summer["leads_to"], [{"id": "inv.sizes.large", "text": "Which buildings are large?", "why": "Compare with size"}])

    def test_every_topic_and_scope_counts_its_questions_by_what_the_data_supports(self):
        inventory = self.scope("inventory", facts=("column:gross_floor_area",))
        self.assertEqual(inventory["counts"], {"questions": 5, "available": 3, "needs_data": 1, "planned": 1})
        self.assertEqual([topic["counts"]["questions"] for topic in inventory["topics"]], [2, 3])
        self.assertEqual(self.scope("property")["counts"], {"questions": 1, "available": 0, "needs_data": 1, "planned": 0})

    def test_what_the_organization_has_is_shown_for_each_kind_of_data_questions_ask_for(self):
        data = {item["fact"]: item["has"] for item in self.mapped(facts=("meters", "labels"))["data"]}

        self.assertEqual({fact for fact, has in data.items() if has}, {"meters", "labels"})
        self.assertEqual(
            set(data), {"meters", "labels", "access_levels", "documents", "elements", "measures", "building_files", "cycles>=2"}
        )

    def test_the_catalog_that_comes_with_seed_is_in_two_scopes_and_none_of_its_questions_is_lost(self):
        catalog = question_map.shipped_catalog()
        scopes = {scope["agent"]: scope for scope in self.mapped(catalog=catalog)["scopes"]}

        rejected = sum(1 for question in catalog.questions if question.status == "rejected")
        self.assertEqual(sum(scope["counts"]["questions"] for scope in scopes.values()) + rejected, len(catalog.questions))
        for agent, prefix in (("inventory", "inv."), ("property", "prop.")):
            ids = [q["id"] for t in scopes[agent]["topics"] for q in t["questions"]]
            self.assertTrue(ids)
            self.assertTrue(all(item.startswith(prefix) for item in ids), agent)
            for scope_counts in (scopes[agent]["counts"],):
                self.assertEqual(sum(scope_counts[state] for state in question_map.STATES), scope_counts["questions"])


@override_settings(SEED_AGENT_ENABLED=True)
class QuestionMapEndpointTests(AgentAdminTestCase):
    def questions(self, organization=None):
        return self.client.get(self.url("questions", organization))

    def test_an_owner_sees_the_map_with_the_portfolio_and_the_building_apart(self):
        self.login_as_root_owner()
        response = self.questions()

        self.assertEqual(response.status_code, 200)
        scopes = {scope["agent"]: scope for scope in response.json()["scopes"]}
        self.assertEqual(set(scopes), {"inventory", "property"})
        self.assertGreater(scopes["inventory"]["counts"]["questions"], 100)
        self.assertGreater(scopes["property"]["counts"]["questions"], 20)

    def test_it_says_what_the_organizations_data_supports(self):
        self.login_as_root_owner()

        def by_id():
            return {
                question["id"]: question
                for scope in self.questions().json()["scopes"]
                for topic in scope["topics"]
                for question in topic["questions"]
            }

        metered = next(item for item in by_id().values() if item["state"] != "planned" and item["requires"] == ["meters"])
        self.assertEqual((metered["state"], metered["missing"]), ("needs_data", ["meters"]))
        self.assertFalse({item["fact"]: item["has"] for item in self.questions().json()["data"]}["meters"])

        Meter.objects.create(property=self.root_view.property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)

        after = by_id()[metered["id"]]
        self.assertEqual((after["state"], after["missing"]), ("available", []))
        self.assertTrue({item["fact"]: item["has"] for item in self.questions().json()["data"]}["meters"])

    def test_only_an_owner_sees_it(self):
        for login in (self.login_as_root_member, self.login_as_child_member):
            login()
            self.assertEqual(self.questions().status_code, 403)

    def test_it_is_not_there_when_the_server_has_no_agent_and_not_for_another_organization(self):
        self.login_as_root_owner()
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertEqual(self.questions().status_code, 404)
        self.assertEqual(self.questions(self.other_org).status_code, 403)
