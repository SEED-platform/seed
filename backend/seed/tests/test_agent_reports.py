"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Inventory questions that ask for a report on a text field across the access levels: a breakdown of its values, and the
inconsistencies in how they are written
"""

import csv
import io
import json
from datetime import date
from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent import reports
from seed.agent.columns import property_columns
from seed.agent.llm import AgentLLMError
from seed.agent.org_agent import LABEL_FIELD, Field, OrgAgent, PlanError, parse_plan, scoped_views
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import Column, Cycle, PropertyView
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.tests.util import AccessLevelBaseTestCase

LEVELS = ["X1", "X2"]


def text_field():
    return Field("property_type_2", "Property Type", "text", column={"column_name": "property_type", "is_extra_data": False})


class ReportPlanTests(SimpleTestCase):
    def setUp(self):
        self.fields = {
            "property_type_2": text_field(),
            "site_eui_1": Field("site_eui_1", "Site EUI", "number", column={"column_name": "site_eui"}),
            LABEL_FIELD: Field(LABEL_FIELD, "Labels", "label"),
        }

    def plan(self, report, levels=LEVELS, **extra):
        return parse_plan(json.dumps({"report": report, **extra}), self.fields, levels)

    def test_a_report_of_all_the_buildings_has_no_conditions(self):
        plan = self.plan({"kind": "breakdown", "field": "property_type_2", "level": "x1"})
        self.assertEqual(plan.conditions, [])
        self.assertEqual((plan.report.kind, plan.report.label, plan.report.level), ("breakdown", "Property Type", "X1"))

    def test_a_report_can_narrow_the_buildings_with_conditions(self):
        plan = self.plan(
            {"kind": "inconsistencies", "field": "property_type_2", "level": "all"},
            conditions=[{"field": "site_eui_1", "op": ">", "value": 100}],
        )
        self.assertEqual(len(plan.conditions), 1)
        self.assertIsNone(plan.report.level)

    def test_no_level_or_all_levels_means_every_level_and_quotes_around_a_name_are_ignored(self):
        for level in (None, "", "all", "Each", "every"):
            with self.subTest(level=level):
                self.assertIsNone(self.plan({"kind": "breakdown", "field": "property_type_2", "level": level}).report.level)
        self.assertEqual(self.plan({"kind": "breakdown", "field": "property_type_2", "level": ' "X2" '}).report.level, "X2")

    def test_a_question_without_a_report_has_none(self):
        self.assertIsNone(self.plan(None, conditions=[{"field": "site_eui_1", "op": ">", "value": 100}]).report)

    def test_a_level_the_organization_does_not_have_is_refused_so_the_model_can_try_again(self):
        with self.assertRaisesMessage(PlanError, "no access level “X9”. Use one of: X1, X2") as raised:
            self.plan({"kind": "breakdown", "field": "property_type_2", "level": "X9"})
        self.assertTrue(raised.exception.retry)

    def test_a_report_is_only_on_a_text_field(self):
        for field in ("site_eui_1", LABEL_FIELD, "nothing_9", None):
            with self.subTest(field=field), self.assertRaisesMessage(PlanError, "text field") as raised:
                self.plan({"kind": "breakdown", "field": field, "level": "X1"})
            self.assertTrue(raised.exception.retry)

    def test_a_report_is_a_breakdown_or_inconsistencies(self):
        with self.assertRaisesMessage(PlanError, "breakdown or inconsistencies"):
            self.plan({"kind": "chart", "field": "property_type_2", "level": "X1"})

    def test_an_organization_without_access_levels_has_nothing_to_report_by(self):
        with self.assertRaisesMessage(PlanError, "no access levels") as raised:
            self.plan({"kind": "breakdown", "field": "property_type_2", "level": "all"}, levels=[])
        self.assertFalse(raised.exception.retry)


def counts(*rows):
    """(path, value, buildings) as `value_counts` gives them, from (X1, X2, value, buildings)"""
    return [({"root": "Org", **({"X1": x1} if x1 else {}), **({"X2": x2} if x2 else {})}, value, number) for x1, x2, value, number in rows]


class BreakdownTableTests(SimpleTestCase):
    def test_a_level_is_counted_by_the_instance_each_building_is_in_whatever_its_depth(self):
        table = reports.breakdown_table(
            counts(("North", "Alpha", "Office", 2), ("North", "Beta", "Retail", 1), ("South", None, "Office", 4), (None, None, "Hotel", 3)),
            LEVELS,
            "X1",
        )
        self.assertEqual(table["values"], ["Office", "Retail"])
        self.assertEqual(
            table["rows"],
            [{"name": "South", "total": 4, "counts": [4, 0], "other": 0}, {"name": "North", "total": 3, "counts": [2, 1], "other": 0}],
        )
        self.assertEqual(table["totals"], {"total": 7, "counts": [6, 1], "other": 0})
        self.assertEqual(table["not_at_level"], 3)  # the hotel is assigned to the root, above the level

    def test_instances_with_the_same_name_under_different_parents_are_not_one(self):
        table = reports.breakdown_table(
            counts(("North", "Alpha", "Office", 2), ("South", "Alpha", "Retail", 1), ("South", "Beta", "Retail", 1)), LEVELS, "X2"
        )
        self.assertEqual([row["name"] for row in table["rows"]], ["North / Alpha", "Beta", "South / Alpha"])

    def test_a_blank_value_is_its_own_value(self):
        table = reports.breakdown_table(counts(("North", None, "", 2), ("North", None, "Office", 1)), LEVELS, "X1")
        self.assertEqual(table["values"], ["", "Office"])

    def test_values_beyond_the_columns_shown_and_instances_beyond_the_rows_shown_are_added_up(self):
        many = [(f"Site {number:02}", None, f"Type {number:02}", number + 1) for number in range(reports.MAX_ROWS + 3)]
        table = reports.breakdown_table(counts(*many), LEVELS, "X1")
        self.assertEqual(len(table["values"]), reports.MAX_VALUES)
        self.assertEqual(len(table["rows"]), reports.MAX_ROWS)
        self.assertEqual(table["more_rows"], 3)
        self.assertEqual(table["totals"]["total"], sum(number + 1 for number in range(reports.MAX_ROWS + 3)))
        self.assertEqual(table["totals"]["counts"], sorted(table["totals"]["counts"], reverse=True))
        self.assertEqual(sum(table["totals"]["counts"]) + table["totals"]["other"], table["totals"]["total"])
        for row in table["rows"]:
            self.assertEqual(sum(row["counts"]) + row["other"], row["total"])


class VariantTests(SimpleTestCase):
    def sets(self, values, meaning=()):
        variants = reports.Variants(values)
        reports.join_formatting(variants, values)
        reports.join_spelling(variants, values)
        for group in meaning:
            for value in group[1:]:
                variants.join(group[0], value, "meaning")
        return sorted((sorted(found), bases) for found, bases in variants.sets())

    def test_case_punctuation_spacing_plurals_and_word_order_are_formatting(self):
        values = ["Office", "office", "Offices", "OFFICE ", "Medical Office", "Office, Medical", "Multifamily", "Multi-Family", "Retail"]
        self.assertEqual(
            self.sets(values),
            [
                (["Medical Office", "Office, Medical"], ["formatting"]),
                (["Multi-Family", "Multifamily"], ["formatting"]),
                (["OFFICE ", "Office", "Offices", "office"], ["formatting"]),
            ],
        )

    def test_a_misspelling_is_spelling(self):
        self.assertEqual(self.sets(["Supermarket", "Supermaket", "Hotel", "Motel"]), [(["Supermaket", "Supermarket"], ["spelling"])])

    def test_values_that_differ_only_in_their_numbers_are_not_a_misspelling(self):
        self.assertEqual(self.sets(["Distribution Center 10", "Distribution Center 11"]), [])

    def test_the_basis_lists_each_reason_for_a_set(self):
        found = self.sets(["Office", "Offices", "Workplace"], meaning=[["Office", "Workplace"]])
        self.assertEqual(found, [(["Office", "Offices", "Workplace"], ["formatting", "meaning"])])

    def test_the_models_groups_hold_only_the_values_it_was_given_and_each_in_one_group(self):
        offered = {"Office", "Workplace", "Retail", "Shop"}
        reply = json.dumps(
            {"groups": [["Office", "Workplace", "Invented"], ["Workplace", "Retail"], ["Retail", "Shop"], "Hotel", ["Solo"]]}
        )
        self.assertEqual(reports.parse_meaning_groups(f"Here: {reply}", offered), [["Office", "Workplace"], ["Retail", "Shop"]])
        for reply in ("no json", '{"other": []}', '{"groups": "Office"}', "{"):
            with self.subTest(reply=reply):
                self.assertIsNone(reports.parse_meaning_groups(reply, offered))


class ReportBuildingsTestCase(AccessLevelBaseTestCase):
    """An organization with two access levels below its root, and twelve buildings with a property type in them"""

    def setUp(self):
        super().setUp()
        self.org.access_level_names = ["root", "X1", "X2"]
        self.org.save()
        self.north = self.org.add_new_access_level_instance(self.org.root.id, "North")
        child_id = self.child_level_instance.id
        child_alpha = self.org.add_new_access_level_instance(child_id, "Alpha")
        child_beta = self.org.add_new_access_level_instance(child_id, "Beta")
        north_alpha = self.org.add_new_access_level_instance(self.north.id, "Alpha")
        north_gamma = self.org.add_new_access_level_instance(self.north.id, "Gamma")
        # Adding instances moves the bounds of the others in the tree
        self.child = AccessLevelInstance.objects.get(pk=child_id)
        self.north = AccessLevelInstance.objects.get(pk=self.north.id)
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        for name, property_type, ali, gfa in (
            ("A1", "Office", child_alpha, 200_000),
            ("A2", "Office", child_alpha, 50_000),
            ("A3", "Offices", child_alpha, 300_000),
            ("B1", "Office", child_beta, 150_000),
            ("B2", "Retail", child_beta, 20_000),
            ("N1", "office", north_alpha, 400_000),
            ("N2", "Multi-family", north_alpha, 90_000),
            ("G1", "Multifamily", north_gamma, 60_000),
            ("G2", "Multi-Family Housing", north_gamma, 70_000),
            ("H1", "Hotel", self.north, 500_000),  # assigned to the level itself
            ("R1", "Retail", self.org.root, 10_000),  # assigned above the levels
            ("B3", None, child_beta, 80_000),
        ):
            self.add_building(name, property_type, ali, gfa)
        self.property_type = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="property_type")
        self.gfa = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="gross_floor_area")
        self.type_id = f"property_type_{self.property_type.id}"

    def add_building(self, name, property_type, ali, gfa, **state):
        prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=ali)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(
            property_name=name, property_type=property_type, gross_floor_area=gfa, **state
        )
        return FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def ask(self, plan, *replies, question="at the X1 access level, give me a breakdown of property types", ali=None, **llm_options):
        llm = FakeLLM(chat_replies=[json.dumps(plan), *replies], **llm_options)
        events = list(OrgAgent(llm).ask(self.org, ali or self.org.root, self.cycle, question, []))
        return events, llm

    def report(self, events):
        found = next((event for event in events if event["type"] == "report"), None)
        if found is None:
            self.fail(f"No report in the events: {events}")
        return found

    def breakdown(self, level="X1", **extra):
        return {"report": {"kind": "breakdown", "field": self.type_id, "level": level}, **extra}


class ReportQuestionTests(ReportBuildingsTestCase):
    def test_what_a_report_did_not_apply_is_said(self):
        events, llm = self.ask(self.breakdown(unsupported="the East region"))
        self.assertEqual(self.report(events)["could_not_express"], "the East region")
        self.assertIn('"could_not_express": "the East region"', llm.stream_calls[0][1]["content"])

    def test_the_model_is_told_the_access_levels_and_how_to_ask_for_a_report(self):
        _, llm = self.ask(self.breakdown())
        system = llm.chat_calls[0][0]["content"]
        self.assertIn('Access levels of the organization, from the top: ["X1", "X2"]', system)
        self.assertIn('"report"', system)

    def test_a_breakdown_at_one_level_counts_the_buildings_of_each_instance_of_that_level_only(self):
        events, _ = self.ask(self.breakdown("X1"))

        report = self.report(events)
        self.assertEqual([table["level"] for table in report["tables"]], ["X1"])
        table = report["tables"][0]
        by_instance = {
            row["name"]: {value: count for value, count in zip(table["values"], row["counts"], strict=True) if count}
            for row in table["rows"]
        }
        self.assertEqual(
            by_instance,
            {
                "child": {"Office": 3, "Offices": 1, "Retail": 1, "": 1},
                "North": {"office": 1, "Multi-family": 1, "Multifamily": 1, "Multi-Family Housing": 1, "Hotel": 1},
            },
        )
        self.assertEqual(table["totals"]["total"], 11)  # every building that is in an X1
        self.assertEqual(table["not_at_level"], 1)  # the one assigned to the root
        self.assertEqual((report["count"], report["total"]), (12, 12))
        self.assertEqual(report["field"], "Property Type")
        self.assertEqual(report["cycle_id"], self.cycle.id)

    def test_every_level_gets_its_own_table_when_none_is_named(self):
        report = self.report(self.ask(self.breakdown("all"))[0])
        self.assertEqual([table["level"] for table in report["tables"]], ["X1", "X2"])
        x2 = report["tables"][1]
        # Alpha is under both X1s, so each is named by its parent
        self.assertEqual(sorted(row["name"] for row in x2["rows"]), ["Beta", "Gamma", "North / Alpha", "child / Alpha"])
        self.assertEqual(x2["not_at_level"], 2)  # the hotel at X1 and the retail at the root
        self.assertEqual(x2["totals"]["total"], 10)

    def test_conditions_narrow_the_buildings_counted(self):
        plan = self.breakdown("X1", conditions=[{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 100_000}])
        events, _ = self.ask(plan)

        report = self.report(events)
        self.assertEqual((report["count"], report["total"]), (5, 12))  # A1, A3, B1, N1, H1
        self.assertEqual(report["tables"][0]["totals"]["total"], 5)
        self.assertEqual([item["kind"] for item in report["interpretation"]], ["filter"])
        self.assertEqual(report["tables"][0]["not_at_level"], 0)

    def test_nothing_matching_the_conditions_is_an_error(self):
        plan = self.breakdown("X1", conditions=[{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 9_000_000}])
        events, _ = self.ask(plan)
        self.assertEqual(
            events[-1], {"type": "error", "message": "No building matches those conditions, so there is nothing to report on."}
        )

    def test_a_user_sees_only_the_buildings_of_their_own_access_level(self):
        events, _ = self.ask(self.breakdown("all"), ali=self.child)

        report = self.report(events)
        self.assertEqual((report["count"], report["total"]), (6, 6))
        x1, x2 = report["tables"]
        self.assertEqual([row["name"] for row in x1["rows"]], ["child"])
        self.assertEqual(sorted(row["name"] for row in x2["rows"]), ["Alpha", "Beta"])  # no longer ambiguous: the other Alpha is hidden
        self.assertNotIn("Hotel", json.dumps(report))
        self.assertNotIn("North", json.dumps(report))

    def test_a_text_column_in_extra_data_can_be_reported_on(self):
        Column.objects.create(organization=self.org, table_name="PropertyState", column_name="campus", is_extra_data=True)
        self.add_building("C1", "Office", self.child, 1, extra_data={"campus": "East"})
        self.add_building("C2", "Office", self.child, 1, extra_data={"campus": "West"})
        column = Column.objects.get(organization=self.org, column_name="campus")
        plan = {"report": {"kind": "breakdown", "field": f"campus_{column.id}", "level": "X1"}}

        events, _ = self.ask(plan, question="breakdown of campus at X1")

        table = self.report(events)["tables"][0]
        self.assertEqual(table["values"][:3], ["", "East", "West"])
        self.assertEqual(table["totals"]["counts"][:3], [11, 1, 1])  # the 11 buildings in an X1 have no campus

    def test_the_answer_is_the_models_summary_of_what_seed_counted(self):
        events, llm = self.ask(self.breakdown("X1"), tokens=("Mostly offices.",))

        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual("".join(event["text"] for event in events if event["type"] == "token"), "Mostly offices.")
        self.assertNotIn("result", {event["type"] for event in events})  # the grid has nothing to filter
        system, user = llm.stream_calls[0]
        self.assertIn("breakdown", system["content"])
        facts = json.loads(user["content"].split("Facts:\n", 1)[1])
        self.assertEqual(facts["tables"][0]["level"], "X1")
        self.assertEqual(facts["tables"][0]["instances_of_this_level"], 2)
        self.assertEqual(facts["tables"][0]["buildings_in_these_instances"], 11)
        self.assertEqual(facts["tables"][0]["buildings_assigned_above_this_level"], 1)
        self.assertEqual(facts["tables"][0]["largest_instances"][0]["name"], "child")

    def test_a_plain_summary_stands_in_when_the_model_cannot_summarize(self):
        events, _ = self.ask(self.breakdown("X1"), stream_error=AgentLLMError("down"))

        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertIn("12 buildings were counted by Property Type", text)
        self.assertIn("At X1: 2 instances", text)
        self.assertEqual(events[-1]["type"], "done")

    def test_inconsistencies_are_the_values_written_differently_and_where_each_is_used(self):
        plan = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "X1"}}
        meaning = json.dumps({"groups": [["Multi-family", "Multi-Family Housing"], ["Office", "Invented"]]})

        events, llm = self.ask(plan, meaning, question="list inconsistencies in property type across all the access levels")

        report = self.report(events)
        self.assertEqual(report["kind"], "inconsistencies")
        self.assertEqual(report["levels"], ["X1"])
        self.assertEqual((report["distinct"], report["blank"]), (8, 1))
        self.assertEqual(len(report["groups"]), 2)  # Retail and Hotel are written one way each
        office, multifamily = report["groups"]
        self.assertEqual(office["basis"], ["formatting"])
        self.assertEqual(
            [(item["value"], item["buildings"]) for item in office["variants"]], [("Office", 3), ("Offices", 1), ("office", 1)]
        )
        self.assertEqual(office["buildings"], 5)
        self.assertEqual(office["variants"][0]["where"], [{"level": "X1", "places": ["child"], "more": 0}])
        self.assertEqual(office["variants"][2]["where"], [{"level": "X1", "places": ["North"], "more": 0}])
        self.assertEqual(multifamily["basis"], ["formatting", "meaning"])
        self.assertEqual(sorted(item["value"] for item in multifamily["variants"]), ["Multi-Family Housing", "Multi-family", "Multifamily"])
        # the model was offered one value of each set found by SEED, and neither counts nor places
        offered = json.loads(llm.chat_calls[1][-1]["content"].split("Values: ", 1)[1])
        self.assertEqual(offered, ["Office", "Retail", "Hotel", "Multi-Family Housing", "Multi-family"])
        # and what it is asked to summarize says why values were put together, not only that they were
        facts = json.loads(llm.stream_calls[0][-1]["content"].split("Facts:\n", 1)[1])
        self.assertEqual([item["buildings_using_any_of_them"] for item in facts["largest_sets"]], [5, 3])
        self.assertEqual(
            facts["largest_sets"][1]["why_grouped"], [reports.GROUPED_BECAUSE["formatting"], reports.GROUPED_BECAUSE["meaning"]]
        )

    def test_every_level_is_searched_for_where_a_way_of_writing_a_value_is_used(self):
        plan = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "all"}}
        report = self.report(self.ask(plan, json.dumps({"groups": []}))[0])

        self.assertEqual(report["levels"], ["X1", "X2"])
        office = report["groups"][0]["variants"][0]
        self.assertEqual(office["value"], "Office")
        self.assertEqual(
            office["where"],
            [{"level": "X1", "places": ["child"], "more": 0}, {"level": "X2", "places": ["child / Alpha", "Beta"], "more": 0}],
        )

    def test_a_model_that_cannot_compare_meanings_leaves_the_rest_of_the_report_and_says_so(self):
        plan = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "X1"}}
        events, _ = self.ask(plan, "not json")

        report = self.report(events)
        self.assertIn(reports.NO_MEANING_NOTE, report["assumptions"])
        self.assertEqual([group["variants"][0]["value"] for group in report["groups"]], ["Office", "Multi-family"])

    def test_a_field_without_values_has_nothing_to_compare_and_the_model_is_not_asked(self):
        Column.objects.create(organization=self.org, table_name="PropertyState", column_name="campus", is_extra_data=True)
        column = Column.objects.get(organization=self.org, column_name="campus")
        plan = {"report": {"kind": "inconsistencies", "field": f"campus_{column.id}", "level": "X1"}}

        events, llm = self.ask(plan, question="inconsistencies in campus")

        report = self.report(events)
        self.assertEqual((report["groups"], report["distinct"], report["blank"]), ([], 0, 12))
        self.assertEqual(len(llm.chat_calls), 1)  # the plan only
        self.assertEqual(report["assumptions"], [])

    def test_values_are_redacted_before_the_model_sees_them(self):
        self.add_building("S1", "password: hunter2xyz", self.child, 1)
        compared = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "X1"}}
        _, llm = self.ask(compared, json.dumps({"groups": []}))
        self.assertNotIn("hunter2xyz", json.dumps(llm.chat_calls[1]))
        self.assertIn("[REDACTED]", llm.chat_calls[1][-1]["content"])

        _, llm = self.ask(self.breakdown("X1"))
        self.assertNotIn("hunter2xyz", json.dumps(llm.stream_calls))
        self.assertIn("[REDACTED]", json.dumps(llm.stream_calls))


class InconsistenciesExportTests(ReportBuildingsTestCase):
    """The buildings that hold the values of an inconsistencies report, as the file to fix them from"""

    MEANING = json.dumps({"groups": [["Multi-family", "Multi-Family Housing"]]})

    def inconsistencies(self, **extra):
        return {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "X1"}, **extra}

    def export_of(self, plan=None, meaning=MEANING):
        """What the report event offers to export"""
        return self.report(self.ask(plan or self.inconsistencies(), meaning)[0])["export"]

    def body(self, **overrides):
        export = self.export_of()
        return {"cycle_id": self.cycle.id, "field": export["field"], "sets": export["sets"], "view_ids": export["view_ids"], **overrides}

    def table(self, ali=None, **overrides):
        columns = property_columns(self.org.id)
        export = reports.parse_export(self.body(**overrides), columns)
        header, rows = reports.export_table(scoped_views(self.org, ali or self.org.root, self.cycle), self.org, export, columns)
        return header, [dict(zip(header, row, strict=True)) for row in rows]

    def post(self, body):
        url = reverse("api:v4:agent-export-inconsistencies") + f"?organization_id={self.org.id}"
        with override_settings(SEED_AGENT_ENABLED=True):
            return self.client.post(url, data=json.dumps(body), content_type="application/json")

    def test_the_report_offers_every_set_of_values_with_the_one_to_keep_first(self):
        self.assertEqual(
            self.export_of(),
            {
                "field": self.type_id,
                "view_ids": None,
                "sets": [
                    {"basis": ["formatting"], "values": ["Office", "Offices", "office"]},
                    {"basis": ["formatting", "meaning"], "values": ["Multi-Family Housing", "Multi-family", "Multifamily"]},
                ],
            },
        )

    def test_the_sets_are_not_cut_short_like_the_groups_shown(self):
        with mock.patch.object(reports, "MAX_GROUPS", 1):
            events, _ = self.ask(self.inconsistencies(), self.MEANING)

        report = self.report(events)
        self.assertEqual((len(report["groups"]), report["more_groups"]), (1, 1))
        self.assertEqual(len(report["export"]["sets"]), 2)

    def test_conditions_that_narrow_the_buildings_limit_the_export_to_the_buildings_to_fix(self):
        plan = self.inconsistencies(conditions=[{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 100_000}])
        export = self.export_of(plan)

        names = set(PropertyView.objects.filter(id__in=export["view_ids"]).values_list("state__property_name", flat=True))
        self.assertEqual(names, {"A1", "A3", "B1", "N1"})  # the hotel over 100,000 sqft has no value written two ways

    def test_there_is_nothing_to_export_when_no_values_are_written_differently(self):
        Column.objects.create(organization=self.org, table_name="PropertyState", column_name="campus", is_extra_data=True)
        column = Column.objects.get(organization=self.org, column_name="campus")
        plan = {"report": {"kind": "inconsistencies", "field": f"campus_{column.id}", "level": "X1"}}

        self.assertIsNone(self.report(self.ask(plan, question="inconsistencies in campus")[0])["export"])

    def test_a_breakdown_has_nothing_to_fix(self):
        self.assertNotIn("export", self.report(self.ask(self.breakdown("X1"))[0]))

    def test_a_report_of_more_buildings_than_an_export_can_name_is_not_exportable_and_says_so(self):
        plan = self.inconsistencies(conditions=[{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 100_000}])
        with mock.patch.object(reports, "MAX_EXPORT_VIEWS", 2):
            report = self.report(self.ask(plan, self.MEANING)[0])

        self.assertIsNone(report["export"])
        self.assertTrue(any("cannot be exported" in note for note in report["assumptions"]))

    def test_only_the_sets_with_the_most_buildings_are_exported_when_there_are_too_many(self):
        with mock.patch.object(reports, "MAX_EXPORT_SETS", 1):
            report = self.report(self.ask(self.inconsistencies(), self.MEANING)[0])

        self.assertEqual([item["values"][0] for item in report["export"]["sets"]], ["Office"])
        self.assertIn("Only the 1 sets with the most buildings are in the export.", report["assumptions"])

    def test_every_building_of_a_set_has_a_row_with_the_value_to_keep(self):
        header, rows = self.table()

        self.assertEqual(header[:2], ["Property View ID", "Property ID"])
        self.assertIn("Property Name", header)
        self.assertEqual(
            header[header.index("X1") :], ["X1", "X2", "Field", "Current Value", "Suggested Value", "Change Needed", "Set", "Why Grouped"]
        )
        # not the retail, the hotel or the building without a type: their values are written one way, or not at all
        self.assertEqual([row["Property Name"] for row in rows], ["A1", "A2", "B1", "A3", "N1", "G2", "N2", "G1"])
        a3 = next(row for row in rows if row["Property Name"] == "A3")
        self.assertEqual(
            {key: a3[key] for key in header[header.index("X1") :]},
            {
                "X1": "child",
                "X2": "Alpha",
                "Field": "Property Type",
                "Current Value": "Offices",
                "Suggested Value": "Office",
                "Change Needed": "Yes",
                "Set": "1",
                "Why Grouped": "formatting",
            },
        )
        self.assertEqual(a3["Property View ID"], str(PropertyView.objects.get(state__property_name="A3").id))
        self.assertEqual(a3["Property ID"], str(PropertyView.objects.get(state__property_name="A3").property_id))

    def test_a_building_that_has_the_value_to_keep_needs_no_change(self):
        _, rows = self.table()

        needs = {row["Property Name"]: row["Change Needed"] for row in rows}
        self.assertEqual(needs, {"A1": "No", "A2": "No", "B1": "No", "A3": "Yes", "N1": "Yes", "G2": "No", "N2": "Yes", "G1": "Yes"})
        second = next(row for row in rows if row["Property Name"] == "G1")
        self.assertEqual(
            (second["Set"], second["Why Grouped"], second["Suggested Value"]), ("2", "formatting; meaning", "Multi-Family Housing")
        )

    def test_a_building_a_user_cannot_see_is_not_in_the_file_whatever_the_request_names(self):
        everything = [view.id for view in PropertyView.objects.all()]
        _, rows = self.table(ali=self.child, view_ids=everything)

        self.assertEqual(sorted(row["Property Name"] for row in rows), ["A1", "A2", "A3", "B1"])

    def test_the_export_of_a_narrowed_report_is_only_for_its_buildings(self):
        _, rows = self.table(view_ids=[PropertyView.objects.get(state__property_name="A3").id])

        self.assertEqual([row["Property Name"] for row in rows], ["A3"])

    def test_values_are_exported_as_stored_and_never_run_as_formulas(self):
        self.add_building("=HYPERLINK(1)", "Office ", self.child, 1)
        sets = [{"basis": ["formatting"], "values": ["Office", "Office "]}]

        _, rows = self.table(sets=sets)

        (row,) = (row for row in rows if "HYPERLINK" in row["Property Name"])
        self.assertEqual(row["Property Name"], "'=HYPERLINK(1)")  # quoted, as a spreadsheet would otherwise run it
        self.assertEqual(row["Current Value"], "Office ")  # a trailing space is what to fix
        self.assertEqual((row["Suggested Value"], row["Change Needed"]), ("Office", "Yes"))

    def test_cells_are_quoted_only_when_a_spreadsheet_would_run_them(self):
        for text in ("=1+1", "+1", "-1", "@SUM(A1)", "\tcmd"):
            self.assertEqual(reports.spreadsheet_safe(text), f"'{text}")
        for text in ("Office", "1-2", "a=b", "", None):
            self.assertEqual(reports.spreadsheet_safe(text), text or "")

    def test_an_export_that_is_not_what_the_report_offered_is_refused(self):
        columns = property_columns(self.org.id)
        two_or_more = "two or more values"
        cases = {
            "not a text field": ({"field": f"gross_floor_area_{self.gfa.id}"}, "text field"),
            "no such field": ({"field": "nothing_9"}, "text field"),
            "no sets": ({"sets": []}, "no values to export"),
            "sets that are not a list": ({"sets": "Office"}, "no values to export"),
            "a set of one value": ({"sets": [{"basis": [], "values": ["Office"]}]}, two_or_more),
            "a set that is not an object": ({"sets": ["Office"]}, two_or_more),
            "values that are not text": ({"sets": [{"basis": [], "values": ["Office", 3]}]}, two_or_more),
            "a blank value": ({"sets": [{"basis": [], "values": ["Office", ""]}]}, two_or_more),
            "view ids that are not a list": ({"view_ids": "1"}, "list of up to"),
            "view ids that are not numbers": ({"view_ids": [1, "2"]}, "list of up to"),
            "view ids that are booleans": ({"view_ids": [True]}, "list of up to"),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name), self.assertRaisesMessage(ValueError, message):
                reports.parse_export({**self.body(), **change}, columns)
        body = self.body()
        with mock.patch.object(reports, "MAX_EXPORT_SETS", 1), self.assertRaisesMessage(ValueError, "up to 1 sets"):
            reports.parse_export(body, columns)

    def test_only_the_reasons_the_report_gives_are_kept(self):
        sets = [{"basis": ["spelling", "bogus", "formatting"], "values": ["Office", "Offices"]}]
        export = reports.parse_export({**self.body(), "sets": sets}, property_columns(self.org.id))
        self.assertEqual(export.sets[0]["basis"], ["formatting", "spelling"])

    def test_the_file_is_a_csv_of_the_rows_for_the_user_who_asks(self):
        self.login_as_root_owner()
        response = self.post(self.body())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="property-type-inconsistencies.csv"')
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 8)
        self.assertEqual(
            {row["Current Value"] for row in rows}, {"Office", "Offices", "office", "Multi-Family Housing", "Multi-family", "Multifamily"}
        )

    def test_a_user_of_a_lower_access_level_gets_only_their_buildings(self):
        self.login_as_child_member()
        rows = list(csv.DictReader(io.StringIO(self.post(self.body()).content.decode())))

        self.assertEqual(sorted(row["Property Name"] for row in rows), ["A1", "A2", "A3", "B1"])

    def test_the_endpoint_refuses_what_it_cannot_use(self):
        self.login_as_root_owner()
        self.assertEqual(self.post({**self.body(), "cycle_id": 0}).status_code, 404)
        self.assertEqual(self.post({**self.body(), "sets": []}).status_code, 400)
        self.assertEqual(self.post({**self.body(), "field": "nothing_9"}).status_code, 400)
        self.assertEqual(self.post({**self.body(), "view_ids": ["x"]}).status_code, 400)

    def test_the_endpoint_is_off_with_the_agent(self):
        self.login_as_root_owner()
        url = reverse("api:v4:agent-export-inconsistencies") + f"?organization_id={self.org.id}"
        with override_settings(SEED_AGENT_ENABLED=False):
            response = self.client.post(url, data=json.dumps(self.body()), content_type="application/json")
        self.assertEqual(response.status_code, 404)
