"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The catalog of questions the SEED Agent can answer (seed/agent/questions): its checks, its generated drafts, the sheets people
review it by, and the evaluation that holds the agent's planner to it
"""

import csv
import io
import json
import tempfile
import textwrap
from datetime import date
from pathlib import Path
from unittest import mock

import yaml
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from seed.agent import catalog, catalog_eval, catalog_generate, catalog_report
from seed.agent.org_agent import Condition, Field, Plan
from seed.agent.reports import ReportRequest
from seed.models import Cycle
from seed.tests.test_agent import FakeLLM
from seed.tests.test_agent_reports import ReportBuildingsTestCase

TOPIC = """
topic: sizes
agent: inventory
title: Sizes
questions:
  - id: inv.sizes.large
    text: Which buildings are larger than 100,000 sqft?
    intent: filter
    expected:
      conditions:
        - {field: gross_floor_area, op: '>', value: 100000}
    leads_to:
      - {id: inv.sizes.small, why: See the other end}
  - id: inv.sizes.small
    text: Which buildings are smaller than 10,000 sqft?
    intent: filter
    expected:
      conditions:
        - {field: gross_floor_area, op: '<', value: 10000}
    leads_to:
      - {id: inv.sizes.large, why: See the other end}
"""

CONCEPTS = """
concepts:
  columns:
    - {id: site_eui, label: site EUI, kind: number, topic: sizes, values: [100], flags: [record]}
templates:
  - {id: number-over, for: columns, kind: number, each: values, intent: filter, text: 'Which buildings have {label} over {value}?', expected: {conditions: [{field: '{column}', op: '>', value: '{value}'}]}}
"""


def write(directory: Path, **files: str) -> Path:
    for name, text in files.items():
        (directory / f"{name.replace('_', '-')}.yaml").write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return directory


class CatalogFilesTestCase(SimpleTestCase):
    """A catalog of its own in a temporary directory"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)

    def load(self, **files: str) -> catalog.Catalog:
        write(self.directory, **{"sizes": TOPIC, **files})
        return catalog.load_catalog(self.directory)

    def problems(self, **files: str) -> list[str]:
        return [str(issue) for issue in catalog.validate(self.load(**files))]

    def change(self, old: str, new: str) -> list[str]:
        """The problems of the topic once `old` is `new`"""
        self.assertIn(old, TOPIC)
        return self.problems(sizes=TOPIC.replace(old, new))


class ShippedCatalogTests(SimpleTestCase):
    def setUp(self):
        self.catalog = catalog.load_catalog()

    def test_the_catalog_that_ships_has_no_problems_at_all(self):
        self.assertEqual([str(issue) for issue in catalog.validate(self.catalog)], [])
        self.assertEqual(catalog_generate.generate(self.catalog)[1], [])

    def test_generated_yaml_is_what_generating_makes(self):
        drafts, _ = catalog_generate.generate(self.catalog)
        text = (catalog.QUESTIONS_DIR / catalog.GENERATED_FILE).read_text(encoding="utf-8")
        self.assertEqual(text, catalog_generate.render_generated(drafts), "run `manage.py agent_questions generate`")

    def test_both_agents_have_questions_and_every_decision_has_a_reviewer(self):
        self.assertEqual({question.agent for question in self.catalog.questions}, {"inventory", "property"})
        self.assertTrue(all(question.reviewer for question in self.catalog.questions if question.status != "draft"))


class ValidationTests(CatalogFilesTestCase):
    def test_a_well_formed_catalog_has_no_problems(self):
        self.assertEqual(self.problems(), [])

    def test_yaml_that_does_not_parse_is_said_with_the_file(self):
        problems = self.problems(broken="topic: [unclosed")
        self.assertTrue(any(line.startswith("ERROR") and "broken.yaml" in line for line in problems), problems)

    def test_what_is_wrong_with_a_question_is_said_with_the_question(self):
        condition = "{field: gross_floor_area, op: '>', value: 100000}"
        title = "    text: Which buildings are larger than 100,000 sqft?\n"
        cases = {
            "a field the agent does not have": (condition, "{field: square_footage, op: '>', value: 100000}", "not a field the agent has"),
            "an operator the kind of field does not take": (
                condition,
                "{field: gross_floor_area, op: contains, value: 100000}",
                "cannot be used with number field",
            ),
            "a number given as text": (condition, "{field: gross_floor_area, op: '>', value: lots}", "needs a number"),
            "an intent the agent does not have": ("intent: filter", "intent: record", "questions have an intent of"),
            "a link to nothing": ("id: inv.sizes.small, why", "id: inv.sizes.huge, why", "which is not a question"),
            "a link without a reason": ("why: See the other end}\n  - id", "why: ''}\n  - id", "needs an id and a why"),
            "an id of another topic": ("id: inv.sizes.large\n", "id: inv.other.large\n", "id must look like inv.sizes."),
            "a requirement nobody knows": (title, title + "    requires: [telepathy]\n", "unknown requirement"),
            "a key nobody knows": (title, title + "    colour: red\n", "unknown key"),
        }
        for name, (old, new, message) in cases.items():
            with self.subTest(name):
                problems = self.change(old, new)
                self.assertTrue(any(line.startswith("ERROR") and message in line and "sizes.yaml" in line for line in problems), problems)

    def test_two_questions_cannot_have_the_same_id(self):
        problems = self.problems(sizes=TOPIC.replace("  - id: inv.sizes.small\n", "  - id: inv.sizes.large\n"))
        self.assertTrue(any("id is already used" in line for line in problems), problems)

    def test_a_link_from_one_agent_to_the_other_is_refused(self):
        other = """
            topic: record
            agent: property
            questions:
              - id: prop.record.size
                text: How big is this property?
                intent: record
        """
        problems = self.problems(record=other, sizes=TOPIC.replace("inv.sizes.small, why", "prop.record.size, why", 1))
        self.assertTrue(any("a question of the property agent" in line for line in problems), problems)

    def test_a_question_that_cannot_be_checked_says_why_and_one_that_is_not_supported_says_what_is_missing(self):
        expectation = "    expected:\n      conditions:\n        - {field: gross_floor_area, op: '>', value: 100000}\n"
        self.assertIn(expectation, TOPIC)
        unchecked = TOPIC.replace(expectation, "")
        self.assertTrue(any("should say what is expected" in line for line in self.problems(sizes=unchecked)))
        planned = TOPIC.replace(expectation, "    support: planned\n")
        self.assertTrue(any("needs notes on what is missing" in line for line in self.problems(sizes=planned)))

    def test_a_decision_needs_a_reviewer_and_a_review_of_nothing_is_noticed(self):
        problems = self.problems(reviews="reviews:\n  inv.sizes.large: {status: approved}\n  inv.sizes.gone: {status: draft}\n")
        self.assertTrue(any(line.startswith("ERROR") and "needs a reviewer" in line for line in problems), problems)
        self.assertTrue(any(line.startswith("WARNING") and "not in the catalog" in line for line in problems), problems)

    def test_a_review_changes_the_question_it_is_about_and_nothing_else(self):
        loaded = self.load(reviews="reviews:\n  inv.sizes.large: {status: approved, reviewer: Ann, date: 2026-01-05, notes: Fine}\n")
        by_id = loaded.by_id()
        large, small = by_id["inv.sizes.large"], by_id["inv.sizes.small"]
        self.assertEqual((large.status, large.reviewer, large.reviewed, large.notes), ("approved", "Ann", "2026-01-05", "Fine"))
        self.assertEqual((small.status, small.reviewer), ("draft", ""))


class GenerationTests(CatalogFilesTestCase):
    def test_every_concept_and_template_that_fit_make_a_draft_with_what_the_template_expects(self):
        drafts, issues = catalog_generate.generate(self.load(concepts=CONCEPTS))
        self.assertEqual(issues, [])
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["text"], "Which buildings have site EUI over 100?")
        self.assertEqual(drafts[0]["expected"], {"conditions": [{"field": "site_eui", "op": ">", "value": 100}]})
        self.assertEqual(drafts[0]["id"], "inv.sizes.gen-number-over-site-eui-100")

    def test_a_curated_question_of_the_same_text_wins_over_a_generated_one(self):
        curated = TOPIC.replace("Which buildings are larger than 100,000 sqft?", "Which buildings have site EUI over 100?")
        drafts, _ = catalog_generate.generate(self.load(concepts=CONCEPTS, sizes=curated))
        self.assertEqual(drafts, [])

    def test_a_template_with_a_mistake_is_reported(self):
        broken = CONCEPTS.replace("{value}?'", "{nothing}?'")
        _, issues = catalog_generate.generate(self.load(concepts=broken))
        self.assertTrue(any(issue.level == "error" for issue in issues), issues)

    def test_generating_twice_makes_the_same_text_with_no_yaml_anchors(self):
        loaded = self.load(concepts=CONCEPTS.replace("values: [100]", "values: [100, 200]"))
        first = catalog_generate.render_generated(catalog_generate.generate(loaded)[0])
        self.assertEqual(first, catalog_generate.render_generated(catalog_generate.generate(loaded)[0]))
        self.assertNotIn("&id", first)
        self.assertEqual(len(yaml.safe_load(first)["questions"]), 2)


def plan_of(name: str, op: str, value=None, *, kind="number", value_to=None, **extra) -> Plan:
    return Plan([Condition(Field(name, name, kind, column={"column_name": name}), op, value, value_to)], **extra)


class DifferenceTests(SimpleTestCase):
    def test_a_plan_that_is_what_the_catalog_expects_has_no_differences(self):
        expected = {"conditions": [{"field": "gross_floor_area", "op": ">", "value": 100000}]}
        self.assertEqual(catalog_eval.differences(expected, plan_of("gross_floor_area", ">", 100000.0)), [])

    def test_what_is_missing_what_is_extra_and_what_was_left_out_are_each_said(self):
        expected = {"conditions": [{"field": "site_eui", "op": ">", "value": 100}]}
        problems = catalog_eval.differences(expected, plan_of("site_eui", ">", 90))
        self.assertEqual(problems, ["missing site_eui > 100", "extra site_eui > 90"])
        plan = plan_of("site_eui", ">", 100, unsupported="a sauna")
        self.assertEqual(catalog_eval.differences(expected, plan), ["left out: a sauna"])

    def test_equivalent_operators_and_words_in_a_list_are_the_same_condition(self):
        expected = {"conditions": [{"field": "property_type", "op": ["contains", "="], "value": "office"}]}
        for plan in (
            plan_of("property_type", "contains", "Office", kind="text"),
            plan_of("property_type", "=", "office", kind="text"),
            plan_of("property_type", "contains_any", ["Office", "Offices"], kind="text"),
        ):
            self.assertEqual(catalog_eval.differences(expected, plan), [])
        self.assertTrue(catalog_eval.differences(expected, plan_of("property_type", "contains_any", ["Hotel"], kind="text")))

    def test_a_search_needs_one_of_the_words_that_stand_for_the_idea_and_labels_need_them_all(self):
        words = ["boiler", "boilers", "steam boiler"]
        expected = {"conditions": [{"field": "search", "op": "mentions", "value": words}]}
        self.assertEqual(catalog_eval.differences(expected, plan_of("search", "mentions", ["boiler"], kind="search")), [])
        self.assertTrue(catalog_eval.differences(expected, plan_of("search", "mentions", ["furnace"], kind="search")))
        self.assertTrue(catalog_eval.differences(expected, plan_of("search", "not_mentions", ["boiler"], kind="search")))
        labels = {"conditions": [{"field": "property_type", "op": "contains_any", "value": ["office", "hotel"]}]}
        self.assertTrue(catalog_eval.differences(labels, plan_of("property_type", "contains_any", ["office"], kind="text")))

    def test_a_bound_on_whole_numbers_is_the_same_either_side_of_the_step(self):
        after = {"conditions": [{"field": "year_built", "op": ">", "value": 2015}]}
        for op, value in ((">", 2015), (">", 2015.0), (">=", 2016), (">=", 2016.0)):
            self.assertEqual(catalog_eval.differences(after, plan_of("year_built", op, value)), [], (op, value))
        before = {"conditions": [{"field": "year_built", "op": "<", "value": 1980}]}
        self.assertEqual(catalog_eval.differences(before, plan_of("year_built", "<=", 1979)), [])
        self.assertTrue(catalog_eval.differences(after, plan_of("year_built", ">=", 2015)))  # which includes 2015
        self.assertTrue(catalog_eval.differences(after, plan_of("year_built", "<", 2015)))

    def test_a_question_that_cannot_be_answered_is_expected_not_to_make_a_plan(self):
        expected = {"unsupported": True}
        self.assertEqual(catalog_eval.differences(expected, None), [])
        self.assertEqual(catalog_eval.differences(expected, Plan([], unsupported="all of it")), [])
        self.assertTrue(catalog_eval.differences(expected, plan_of("site_eui", ">", 100)))
        self.assertEqual(
            catalog_eval.differences({"conditions": [{"field": "site_eui", "op": ">", "value": 1}]}, None),
            ["the agent could not make a plan of it"],
        )

    def test_a_sort_and_a_report_are_compared_too(self):
        column = {"column_name": "property_type"}
        report = ReportRequest("breakdown", column, "Property Type", "Region")
        expected = {"report": {"kind": "breakdown", "field": "property_type", "level": "region"}}
        self.assertEqual(catalog_eval.differences(expected, Plan([], report=report)), [])
        self.assertEqual(catalog_eval.differences(expected, Plan([])), ["no report"])
        self.assertEqual(
            catalog_eval.differences({"conditions": [{"field": "site_eui", "op": ">", "value": 1}]}, Plan([], report=report))[-1],
            "a report that the catalog does not expect",
        )
        ranked = plan_of("site_eui", ">", 1, sort=(Field("site_eui", "Site EUI", "number", column={"column_name": "site_eui"}), "desc"))
        wanted = {"conditions": [{"field": "site_eui", "op": ">", "value": 1}], "sort": {"field": "site_eui", "direction": "desc"}}
        self.assertEqual(catalog_eval.differences(wanted, ranked), [])
        backwards = catalog_eval.differences({**wanted, "sort": {"field": "site_eui", "direction": "asc"}}, ranked)
        self.assertTrue(backwards[0].startswith("sort should be site_eui asc"), backwards)


class EvaluationTests(CatalogFilesTestCase):
    def evaluate(self, planner, **options):
        questions = self.load().questions
        return catalog_eval.evaluate(questions, planner, **options)

    def test_each_question_is_put_to_the_planner_and_passes_or_fails_by_what_it_makes_of_it(self):
        def planner(text):
            return plan_of("gross_floor_area", ">", 100000) if "larger" in text else plan_of("gross_floor_area", ">", 50)

        outcomes = {outcome.id: outcome.state for outcome in self.evaluate(planner)}
        self.assertEqual(outcomes, {"inv.sizes.large": "pass", "inv.sizes.small": "fail"})

    def test_an_organization_that_lacks_what_a_question_needs_skips_it_and_so_does_a_planned_one(self):
        loaded = self.load(
            sizes=TOPIC.replace(
                "    leads_to:\n      - {id: inv.sizes.small", "    requires: [meters]\n    leads_to:\n      - {id: inv.sizes.small"
            )
        )
        outcomes = catalog_eval.evaluate(loaded.questions, lambda _: plan_of("gross_floor_area", "<", 10000), facts=set())
        self.assertEqual({outcome.id: outcome.state for outcome in outcomes}, {"inv.sizes.large": "skip", "inv.sizes.small": "pass"})
        self.assertIn("lacks meters", outcomes[0].detail)

    def test_a_question_is_tried_in_each_of_its_wordings(self):
        loaded = self.load(
            sizes=TOPIC.replace(
                "    leads_to:\n      - {id: inv.sizes.small",
                "    variants: ['How many are over 100k sqft?']\n    leads_to:\n      - {id: inv.sizes.small",
                1,
            )
        )
        asked = []

        def planner(text):
            asked.append(text)
            return plan_of("gross_floor_area", ">", 100000)

        outcomes = catalog_eval.evaluate(loaded.questions[:1], planner)
        self.assertEqual([outcome.id for outcome in outcomes], ["inv.sizes.large", "inv.sizes.large~1"])
        self.assertEqual(asked, ["Which buildings are larger than 100,000 sqft?", "How many are over 100k sqft?"])
        self.assertEqual(len(catalog_eval.evaluate(loaded.questions[:1], planner, include_variants=False)), 1)


class ReviewSheetTests(CatalogFilesTestCase):
    def test_the_review_sheet_the_spreadsheet_and_the_map_have_every_question(self):
        loaded = self.load()
        sheet, rows, graph = catalog_report.render_review(loaded), catalog_report.render_csv(loaded), catalog_report.render_map(loaded)
        for question in loaded.questions:
            self.assertIn(question.id, sheet)
            self.assertIn(question.text, rows)
        self.assertIn("flowchart", graph)
        self.assertIn("gross_floor_area > 100000", sheet)

    def test_decisions_in_a_filled_in_spreadsheet_become_reviews_and_nothing_else_changes(self):
        loaded = self.load()
        rows = list(csv.DictReader(io.StringIO(catalog_report.render_csv(loaded))))
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            if row["id"] == "inv.sizes.large":
                row.update(status="approved", reviewer="Ann", reviewed="2026-01-05", notes="Right")
            writer.writerow(row)
        reviews, issues = catalog_report.apply_review_csv(loaded, out.getvalue())
        self.assertEqual(issues, [])
        self.assertEqual(reviews, {"inv.sizes.large": {"status": "approved", "reviewer": "Ann", "date": "2026-01-05", "notes": "Right"}})
        self.assertEqual(yaml.safe_load(catalog_report.render_reviews(reviews))["reviews"], reviews)

    def test_a_decision_with_no_reviewer_a_wrong_status_or_an_unknown_question_is_refused(self):
        loaded = self.load()
        header = "id,status,reviewer,reviewed,notes\n"
        for name, row, message in (
            ("no reviewer", "inv.sizes.large,approved,,,\n", "needs a reviewer"),
            ("wrong status", "inv.sizes.large,maybe,Ann,,\n", "must be one of"),
            ("unknown question", "inv.sizes.nope,approved,Ann,,\n", "not a question"),
        ):
            with self.subTest(name):
                reviews, issues = catalog_report.apply_review_csv(loaded, header + row)
                self.assertEqual(reviews, {})
                self.assertTrue(any(message in issue.message for issue in issues), issues)
        _, issues = catalog_report.apply_review_csv(loaded, "id,question\nx,y\n")
        self.assertTrue(any("needs the columns" in issue.message for issue in issues))


class CommandTests(CatalogFilesTestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command("agent_questions", "--directory", str(self.directory), *args, stdout=out)
        return out.getvalue()

    def test_validate_fails_on_an_error_and_on_a_warning_only_when_strict(self):
        write(self.directory, sizes=TOPIC)
        self.assertIn("2 questions in 1 topics: 0 errors, 0 warnings", self.run_command("validate"))
        write(self.directory, sizes=TOPIC.replace("inv.sizes.small, why", "inv.sizes.huge, why", 1))
        with self.assertRaisesMessage(CommandError, "problems"):
            self.run_command("validate")
        write(
            self.directory,
            sizes=TOPIC.replace("    leads_to:\n      - {id: inv.sizes.large, why: See the other end}", "").replace(
                "    leads_to:\n      - {id: inv.sizes.small, why: See the other end}", ""
            ),
        )
        self.assertIn("0 errors, 2 warnings", self.run_command("validate"))
        with self.assertRaisesMessage(CommandError, "problems"):
            self.run_command("validate", "--strict")

    def test_generate_writes_the_drafts_and_check_says_when_they_are_old(self):
        write(self.directory, sizes=TOPIC, concepts=CONCEPTS)
        with self.assertRaisesMessage(CommandError, "not up to date"):
            self.run_command("generate", "--check")
        self.assertIn("Wrote 1 drafts", self.run_command("generate"))
        self.assertIn("is up to date (1 drafts)", self.run_command("generate", "--check"))
        write(self.directory, concepts=CONCEPTS.replace("values: [100]", "values: [100, 200]"))
        with self.assertRaisesMessage(CommandError, "not up to date"):
            self.run_command("generate", "--check")

    def test_report_writes_the_sheets(self):
        write(self.directory, sizes=TOPIC)
        out = self.directory / "sheets"
        self.assertIn("(2 questions)", self.run_command("report", "--out", str(out)))
        self.assertEqual(sorted(path.name for path in out.iterdir()), ["map.md", "review.csv", "review.md"])

    def test_review_records_a_decision_for_chosen_questions_and_keeps_the_others(self):
        write(self.directory, sizes=TOPIC, reviews="reviews:\n  inv.sizes.small: {status: needs-work, reviewer: Bo, notes: Check}\n")
        with self.assertRaisesMessage(CommandError, "needs --reviewer"):
            self.run_command("review", "--status", "approved", "--id", "inv.sizes.large")
        with self.assertRaisesMessage(CommandError, "Not questions"):
            self.run_command("review", "--status", "draft", "--id", "inv.sizes.nope")
        self.assertIn(
            "Recorded 1 decisions",
            self.run_command("review", "--status", "approved", "--reviewer", "Ann", "--id", "inv.sizes.large"),
        )
        reviews = yaml.safe_load((self.directory / "reviews.yaml").read_text())["reviews"]
        self.assertEqual(reviews["inv.sizes.large"], {"status": "approved", "reviewer": "Ann", "date": date.today().isoformat()})
        self.assertEqual(reviews["inv.sizes.small"], {"status": "needs-work", "reviewer": "Bo", "notes": "Check"})
        self.assertIn("Recorded 2 decisions", self.run_command("review", "--status", "rejected", "--reviewer", "Ann", "--topic", "sizes"))
        with self.assertRaisesMessage(CommandError, "either --from-csv, or --status"):
            self.run_command("review")


class OrganizationFactsTests(ReportBuildingsTestCase):
    def test_what_is_true_of_an_organization_decides_which_questions_make_sense_for_it(self):
        facts = catalog.facts_of(self.org)
        self.assertIn("access_levels", facts)
        self.assertIn("column:property_type", facts)
        self.assertNotIn("meters", facts)
        Cycle.objects.filter(organization=self.org).exclude(pk=self.cycle.pk).delete()
        self.assertNotIn("cycles>=2", catalog.facts_of(self.org))
        Cycle.objects.create(organization=self.org, name="2024", start=date(2024, 1, 1), end=date(2024, 12, 31))
        self.assertIn("cycles>=2", catalog.facts_of(self.org))

    def test_the_planner_of_the_command_puts_each_question_to_the_model_with_the_organizations_fields(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory = Path(folder.name)
        write(directory, sizes=TOPIC)
        plan = {"conditions": [{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 100000}]}
        llm = FakeLLM(chat_replies=[json.dumps(plan), json.dumps(plan)])
        out, report = io.StringIO(), directory / "outcomes.json"
        arguments = ["agent_questions", "--directory", str(directory), "eval", "--org", str(self.org.id), "--json", str(report)]
        with (
            override_settings(SEED_AGENT_ENABLED=True),
            mock.patch("seed.agent.llm.AgentLLM", return_value=llm),
            self.assertRaisesMessage(CommandError, "does not understand"),
        ):
            call_command(*arguments, stdout=out)
        self.assertIn("PASS  inv.sizes.large", out.getvalue())
        self.assertIn("FAIL  inv.sizes.small", out.getvalue())
        self.assertIn("1 understood, 1 not, 0 skipped", out.getvalue())
        self.assertEqual(
            {item["id"]: item["state"] for item in json.loads(report.read_text())}, {"inv.sizes.large": "pass", "inv.sizes.small": "fail"}
        )
        for call in llm.chat_calls:
            self.assertIn(f"gross_floor_area_{self.gfa.id}", call[0]["content"])

    def test_the_command_needs_the_agent_to_be_enabled_and_a_real_organization(self):
        with override_settings(SEED_AGENT_ENABLED=False), self.assertRaisesMessage(CommandError, "not enabled"):
            call_command("agent_questions", "eval", "--org", str(self.org.id), stdout=io.StringIO())
        with override_settings(SEED_AGENT_ENABLED=True), self.assertRaisesMessage(CommandError, "No organization"):
            call_command("agent_questions", "eval", "--org", "999999", stdout=io.StringIO())
