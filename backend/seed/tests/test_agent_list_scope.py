"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Questions asked of only the buildings that the inventory list shows
"""

import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent import coverage, list_scope
from seed.agent.list_scope import ListScope, combined_model
from seed.agent.org_agent import OrgAgent
from seed.models import PropertyView
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.test_agent_reports import ReportBuildingsTestCase

NUMBER = {"filterType": "number", "type": "greaterThan", "filter": 100_000}


def scope_of(raw) -> ListScope:
    scope = ListScope.parse(raw)
    if scope is None:
        raise AssertionError(f"{raw} narrows nothing")
    return scope


class ListScopeTests(SimpleTestCase):
    def test_a_list_that_leaves_every_building_has_no_scope(self):
        for raw in (None, {}, {"filters": {}}, {"filters": None}, {"include_view_ids": []}, {"exclude_view_ids": None}):
            with self.subTest(raw=raw):
                self.assertIsNone(ListScope.parse(raw))

    def test_the_filters_and_the_buildings_named_are_kept(self):
        scope = scope_of({"filters": {"a_1": NUMBER}, "include_view_ids": [1, 2], "exclude_view_ids": [3]})
        self.assertEqual((scope.filters, scope.include_view_ids, scope.exclude_view_ids), ({"a_1": NUMBER}, (1, 2), (3,)))
        self.assertTrue(scope.names_buildings)
        self.assertFalse(scope_of({"filters": {"a_1": NUMBER}}).names_buildings)

    def test_a_wrong_description_is_refused(self):
        cases = {
            "not an object": "all",
            "filters that are a list": {"filters": [NUMBER]},
            "ids that are not a list": {"include_view_ids": "1"},
            "ids that are not numbers": {"exclude_view_ids": [1, "2"]},
            "ids that are booleans": {"include_view_ids": [True]},
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaisesMessage(ValueError, "must be"):
                ListScope.parse(raw)
        with mock.patch.object(list_scope, "MAX_IDS", 2), self.assertRaisesMessage(ValueError, "up to 2 ids"):
            ListScope.parse({"include_view_ids": [1, 2, 3]})

    def test_scopes_that_differ_have_different_keys(self):
        scopes = [
            scope_of(raw)
            for raw in ({"filters": {"a_1": NUMBER}}, {"filters": {"a_2": NUMBER}}, {"include_view_ids": [1]}, {"exclude_view_ids": [1]})
        ]
        self.assertEqual(len({scope.key for scope in scopes}), 4)
        self.assertEqual(scopes[0].key, scope_of({"filters": {"a_1": dict(NUMBER)}}).key)


class CombinedModelTests(SimpleTestCase):
    TEXT = {"filterType": "text", "type": "contains", "filter": "office"}

    def test_columns_filtered_by_only_one_are_kept(self):
        self.assertEqual(combined_model({"a_1": NUMBER}, {"b_2": self.TEXT}), {"a_1": NUMBER, "b_2": self.TEXT})

    def test_a_column_both_filter_gets_both_conditions(self):
        found = {"filterType": "number", "type": "lessThan", "filter": 500_000}
        self.assertEqual(
            combined_model({"a_1": NUMBER}, {"a_1": found}),
            {"a_1": {"filterType": "number", "operator": "AND", "conditions": [NUMBER, found]}},
        )

    def test_conditions_the_grid_could_not_show_are_not_combined(self):
        several = {"filterType": "number", "operator": "AND", "conditions": [NUMBER, NUMBER]}
        self.assertIsNone(combined_model({"a_1": several}, {"a_1": NUMBER}))
        self.assertIsNone(combined_model({"a_1": NUMBER}, {"a_1": self.TEXT}))
        self.assertIsNone(combined_model({"a_1": "legacy"}, {"a_1": NUMBER}))

    def test_the_grids_model_is_not_changed(self):
        listed = {"a_1": NUMBER}
        combined_model(listed, {"a_1": {**NUMBER, "type": "lessThan"}})
        self.assertEqual(listed, {"a_1": NUMBER})


class ListQuestionTests(ReportBuildingsTestCase):
    """The twelve buildings of the reports' organization, of which five are over 100,000 sqft: A1, A3, B1, N1 and H1"""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.big = {f"gross_floor_area_{self.gfa.id}": NUMBER}
        self.offices = {self.type_id: {"filterType": "text", "type": "contains", "filter": "office"}}

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def view_ids(self, *names):
        return [PropertyView.objects.get(state__property_name=name).id for name in names]

    def ask_in(self, scope, plan, *replies, ali=None, suggest=False, question="Which buildings are over 250,000 sqft?"):
        llm = FakeLLM(chat_replies=[json.dumps(plan), *replies])
        in_list = ListScope.parse(scope)
        events = list(OrgAgent(llm).ask(self.org, ali or self.org.root, self.cycle, question, [], suggest=suggest, in_list=in_list))
        return events, llm

    def result(self, events):
        found = next((event for event in events if event["type"] == "result"), None)
        if found is None:
            self.fail(f"No result in the events: {events}")
        return found

    def over(self, value):
        return {"conditions": [{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": value}]}

    def test_only_the_buildings_of_the_list_are_looked_at(self):
        result = self.result(self.ask_in({"filters": self.big}, self.over(250_000))[0])

        self.assertEqual((result["count"], result["total"], result["in_list"]), (3, 5, True))  # A3, N1 and H1 of the five
        self.assertEqual(sorted(result["view_ids"]), sorted(self.view_ids("A3", "N1", "H1")))

    def test_without_a_list_every_building_is_looked_at(self):
        result = self.result(self.ask_in(None, self.over(250_000))[0])
        self.assertEqual((result["count"], result["total"], result["in_list"]), (3, 12, False))

    def test_the_grid_shows_the_filters_of_the_list_and_of_the_answer_so_the_answer_is_exact(self):
        result = self.result(self.ask_in({"filters": {**self.big, **self.offices}}, self.over(250_000))[0])

        self.assertEqual((result["count"], result["total"]), (2, 4))  # A3 and N1 of the four offices over 100,000 sqft
        self.assertTrue(result["exact"])
        model = result["filter_model"]
        self.assertEqual(model[self.type_id], self.offices[self.type_id])
        (key,) = (key for key in model if key.startswith("gross_floor_area_"))
        self.assertEqual([condition["filter"] for condition in model[key]["conditions"]], [100_000, 250_000])

    def test_buildings_the_list_names_are_shown_by_their_ids_as_no_filter_can_say_them(self):
        scope = {"filters": self.big, "exclude_view_ids": self.view_ids("N1")}
        result = self.result(self.ask_in(scope, self.over(250_000))[0])

        self.assertEqual((result["count"], result["total"]), (2, 4))
        self.assertFalse(result["exact"])
        self.assertEqual(sorted(result["view_ids"]), sorted(self.view_ids("A3", "H1")))

    def test_the_buildings_a_list_keeps_are_the_only_ones_looked_at(self):
        result = self.result(self.ask_in({"include_view_ids": self.view_ids("A1", "A2", "N1")}, self.over(100_000))[0])
        self.assertEqual((result["count"], result["total"]), (2, 3))

    def test_a_list_cannot_widen_what_the_user_may_see(self):
        events, _ = self.ask_in(
            {"include_view_ids": self.view_ids("N1", "H1", "A1")}, self.over(100_000), ali=self.child, question="Over 100,000 sqft?"
        )
        result = self.result(events)
        self.assertEqual((result["count"], result["total"], result["view_ids"]), (1, 1, self.view_ids("A1")))  # not North's

    def test_a_list_without_buildings_is_an_error_that_says_so(self):
        events, llm = self.ask_in({"include_view_ids": self.view_ids("N1")}, self.over(1), ali=self.child)
        self.assertEqual([event["type"] for event in events], ["error"])
        self.assertIn("The list has no buildings", events[0]["message"])
        self.assertEqual(llm.chat_calls, [])

    def test_a_filter_that_does_not_fit_the_columns_is_an_error_not_a_failure(self):
        scope = {"filters": {self.type_id: {"filterType": "number", "type": "greaterThan", "filter": "many"}}}
        events, _ = self.ask_in(scope, self.over(1))
        self.assertEqual([event["type"] for event in events], ["error"])

    def test_the_answer_says_that_it_looked_only_at_the_list(self):
        events, llm = self.ask_in({"filters": self.big}, self.over(250_000))
        self.assertIn("Looked at the buildings in the list only (5)", llm.stream_calls[0][1]["content"])
        self.assertEqual(events[-1]["type"], "done")

    def test_a_report_counts_only_the_buildings_of_the_list_and_its_export_is_for_them(self):
        meaning = json.dumps({"groups": []})
        plan = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "X1"}}
        events, _ = self.ask_in({"filters": self.big}, plan, meaning)

        report = self.report(events)
        self.assertEqual((report["count"], report["total"]), (5, 5))
        self.assertIn("Looked at the buildings in the list only (5), not every building you can see.", report["assumptions"])
        # The export is for the buildings of the list that have a value of the set "Office", "Offices" and "office"
        self.assertEqual(sorted(report["export"]["view_ids"]), sorted(self.view_ids("A1", "A3", "B1", "N1")))

    def test_what_follows_is_suggested_for_the_list_and_kept_for_it_alone(self):
        scope = {"filters": self.big}
        with mock.patch.object(coverage, "insight_of", wraps=coverage.insight_of) as insight:
            self.ask_in(scope, self.over(250_000), suggest=True)
            self.ask_in(None, self.over(250_000), suggest=True)

        listed, whole = (call.kwargs for call in insight.call_args_list)
        self.assertEqual((listed["scope"], listed["views"].count()), (scope_of(scope).key, 5))
        self.assertEqual((whole["scope"], whole["views"].count()), ("", 12))


class ListEndpointTests(ReportBuildingsTestCase):
    def post(self, **body):
        url = reverse("api:v4:agent-ask-inventory") + f"?organization_id={self.org.id}"
        question = {"cycle_id": self.cycle.id, "question": "Which buildings are over 250,000 sqft?", **body}
        llm = FakeLLM(
            chat_replies=[json.dumps({"conditions": [{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 250_000}]})]
        )
        with override_settings(SEED_AGENT_ENABLED=True), mock.patch("seed.agent.org_agent.AgentLLM", return_value=llm):
            response = self.client.post(url, data=json.dumps(question), content_type="application/json")
            # a stream is read while the model is still the fake one
            return response, read_events(response) if response.status_code == 200 else []

    def test_the_list_is_what_the_grid_sends_to_filter_its_rows(self):
        self.login_as_root_owner()
        response, events = self.post(list={"filters": {f"gross_floor_area_{self.gfa.id}": NUMBER}})

        self.assertEqual(response.status_code, 200)
        result = next(event for event in events if event["type"] == "result")
        self.assertEqual((result["count"], result["total"]), (3, 5))

    def test_a_list_that_is_not_one_is_refused(self):
        self.login_as_root_owner()
        for value in ("all", {"filters": "x"}, {"include_view_ids": ["1"]}):
            with self.subTest(value=value):
                response, _ = self.post(list=value)
                self.assertEqual(response.status_code, 400)
