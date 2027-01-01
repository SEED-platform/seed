"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Where a building, or the buildings of each property type, sit among similar buildings in the ENERGY STAR Data Explorer data
"""

import csv
import json
from datetime import date
from itertools import pairwise
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from seed.agent import benchmarks, catalog_eval, peers
from seed.agent.catalog import load_catalog
from seed.agent.columns import property_columns
from seed.agent.coverage import BENCHMARK_QUESTION, Insight, insight_of, starters
from seed.agent.list_scope import ListScope
from seed.agent.org_agent import OrgAgent
from seed.agent.property_agent import PropertyAgent
from seed.lib.superperms.orgs.models import Organization
from seed.models import Cycle, PropertyState, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.tests.test_agent_reports import ReportBuildingsTestCase
from seed.utils.benchmark_data import SITE_EUI_DATASETS
from seed.utils.organizations import create_organization

QUESTION = "Where does this building fit among similar buildings?"
OFFICE = benchmarks.TypeMatch("Office", "Office")


def row(percentiles=(10.0, 20.0, 30.0, 40.0, 50.0), sample="100-249", size=benchmarks.ALL, age=benchmarks.ALL, name="Office"):
    return benchmarks.Row(name, size, age, percentiles, None, sample, 2023)


def kind_of(name: str) -> benchmarks.TypeMatch:
    kind = benchmarks.resolve_type(name)
    if kind is None:
        raise AssertionError(f"{name} has no property type in the data")
    return kind


def found(kind: benchmarks.TypeMatch, size: str = benchmarks.ALL, age: str = benchmarks.ALL) -> benchmarks.Match:
    match = benchmarks.find_row(kind, size, age)
    if match is None:
        raise AssertionError(f"no row for {kind} of {size}, {age}")
    return match


def area_under(points) -> float:
    """The area under a curve of (x, y) points, by the trapezoid rule"""
    return sum((x2 - x1) * (y1 + y2) / 2 for (x1, y1), (x2, y2) in pairwise(list(points)))


def peaks(points) -> int:
    """How many peaks a curve of (x, y) points has"""
    heights = [y for _, y in points]
    return sum(1 for before, here, after in zip(heights, heights[1:], heights[2:], strict=False) if here > before and here >= after)


def of_type(events, kind):
    return [event for event in events if event["type"] == kind]


def text_of(events):
    return "".join(event["text"] for event in of_type(events, "token"))


class BenchmarkDataTests(SimpleTestCase):
    def test_every_property_type_of_the_data_is_in_a_category_that_the_data_has(self):
        with SITE_EUI_DATASETS["subcategory"].open(newline="", encoding="utf-8") as handle:
            subtypes = {raw["building_subtype"] for raw in csv.DictReader(handle)}
        with SITE_EUI_DATASETS["category"].open(newline="", encoding="utf-8") as handle:
            categories = {raw["building_type"] for raw in csv.DictReader(handle)}

        self.assertEqual(subtypes - {benchmarks.ALL}, set(benchmarks.CATEGORY_OF), "the data changed: update CATEGORY_OF")
        self.assertLessEqual(set(benchmarks.CATEGORY_OF.values()), categories)

    def test_a_floor_area_and_a_year_are_put_in_the_data_bands(self):
        self.assertEqual(
            [benchmarks.size_band(area) for area in (None, 999, 1_000, 4_999.5, 5_000, 250_000, 999_999, 1_000_000, 9_000_000)],
            [
                benchmarks.ALL,
                benchmarks.ALL,
                "1,000 - 4,999",
                "1,000 - 4,999",
                "5,000 - 9,999",
                "200,000 - 499,999",
                "500,000 - 999,999",
                "1,000,000+",
                "1,000,000+",
            ],
        )
        self.assertEqual(
            [benchmarks.age_band(year) for year in (None, 0, 1850, 1945, 1946, 1985, 2000, 2009, 2010, 2024)],
            [
                benchmarks.ALL,
                benchmarks.ALL,
                "Before 1946",
                "Before 1946",
                "1946-1959",
                "1980-1999",
                "2000-2009",
                "2000-2009",
                "2010 and after",
                "2010 and after",
            ],
        )

    def test_a_property_type_is_the_datas_whatever_its_case_and_spacing_and_never_another_type(self):
        self.assertEqual(benchmarks.resolve_type(" office  "), OFFICE)
        self.assertEqual(benchmarks.resolve_type("Retail Store"), benchmarks.TypeMatch("Retail Store", "Retail"))
        self.assertEqual(benchmarks.resolve_type("Retail"), benchmarks.TypeMatch(None, "Retail"))
        self.assertEqual(benchmarks.resolve_type("Automobile Dealership"), benchmarks.TypeMatch("Vehicle Dealership", "Retail"))
        for unknown in (None, "", "  ", "K-12", "Hotels", "Multifamily", "Offices", "All"):
            with self.subTest(unknown=unknown):
                self.assertIsNone(benchmarks.resolve_type(unknown))

    def test_a_school_is_compared_with_schools_of_its_size(self):
        match = found(kind_of("K-12 School"), "50,000 - 99,999")

        self.assertEqual((match.row.type, match.level, match.relaxed), ("K-12 School", "subcategory", ()))

    def test_a_row_needs_enough_buildings(self):
        self.assertEqual([benchmarks.sample_floor(text) for text in ("≤5", "6-29", "30-49", "1,000-2,499", "")], [0, 6, 30, 1000, 0])
        self.assertFalse(benchmarks.usable(row(sample="6-29")))
        self.assertTrue(benchmarks.usable(row(sample="30-49")))

    def test_the_real_data_has_a_distribution_for_the_common_types(self):
        for name in ("Office", "Retail Store", "Worship Facility", "K-12 School", "Hotel", "Multifamily Housing"):
            with self.subTest(name=name):
                match = found(kind_of(name))
                self.assertEqual(sorted(match.row.percentiles), list(match.row.percentiles))


class FindRowTests(SimpleTestCase):
    """The row of buildings most like a building, from a table of known rows"""

    def table(self, *rows):
        return {(benchmarks.normal(item.type), item.size, item.age): item for item in rows}

    def find(self, kind, size, age, *, subcategory=(), category=()):
        tables = {"subcategory": self.table(*subcategory), "category": self.table(*category)}
        with mock.patch.object(benchmarks, "rows_of", side_effect=lambda dataset: tables[dataset]):
            return benchmarks.find_row(kind, size, age)

    def test_the_row_of_the_size_and_age_is_the_best(self):
        wanted = row(size="200,000 - 499,999", age="1980-1999")
        match = self.find(OFFICE, wanted.size, wanted.age, subcategory=[row(), row(size=wanted.size), wanted])
        self.assertEqual((match.row, match.level, match.relaxed), (wanted, "subcategory", ()))

    def test_a_size_is_kept_over_an_age_and_what_was_left_out_is_said(self):
        size, age = "200,000 - 499,999", "1980-1999"
        match = self.find(OFFICE, size, age, subcategory=[row(), row(size=size), row(age=age)])
        self.assertEqual((match.row.size, match.row.age, match.relaxed), (size, benchmarks.ALL, ("age",)))

        match = self.find(OFFICE, size, age, subcategory=[row(), row(age=age)])
        self.assertEqual((match.row.size, match.row.age, match.relaxed), (benchmarks.ALL, age, ("size",)))

        match = self.find(OFFICE, size, age, subcategory=[row()])
        self.assertEqual(match.relaxed, ("size", "age"))

    def test_a_building_without_a_size_or_age_leaves_nothing_out(self):
        match = self.find(OFFICE, benchmarks.ALL, benchmarks.ALL, subcategory=[row()])
        self.assertEqual(match.relaxed, ())

    def test_a_type_with_too_few_buildings_is_compared_with_its_category(self):
        thin = row(sample="6-29")
        match = self.find(OFFICE, benchmarks.ALL, benchmarks.ALL, subcategory=[thin], category=[row(name="Office")])
        self.assertEqual(match.level, "category")

        # whatever the size: a row of the type's own buildings is kept over a category's row of the size
        size = "200,000 - 499,999"
        match = self.find(OFFICE, size, benchmarks.ALL, subcategory=[row()], category=[row(size=size)])
        self.assertEqual((match.level, match.row.size, match.relaxed), ("subcategory", benchmarks.ALL, ("size",)))

    def test_no_row_with_enough_buildings_is_no_match(self):
        self.assertIsNone(self.find(OFFICE, benchmarks.ALL, benchmarks.ALL, subcategory=[row(sample="≤5")], category=[row(sample="6-29")]))


class CurveTests(SimpleTestCase):
    percentiles = (27.63, 38.9, 46.6, 60.05, 100.77)

    def test_the_curve_passes_through_every_percentile(self):
        curve = benchmarks.Curve(self.percentiles)

        for percent, value in zip(benchmarks.PERCENTS, self.percentiles, strict=True):
            self.assertAlmostEqual(curve.percentile_of(value), percent, places=3)

    def test_the_percentile_of_a_value_rises_with_it(self):
        curve = benchmarks.Curve(self.percentiles)
        values = [0, 10, 27.63, 40, 46.6, 55, 60.05, 80, 100.77, 150, 400]

        percents = [curve.percentile_of(value) for value in values]

        self.assertEqual(percents, sorted(percents))
        self.assertLess(percents[0], 1)
        self.assertGreater(percents[-1], 99)

    def test_the_curve_is_a_density_with_about_all_of_its_area(self):
        points = benchmarks.Curve(self.percentiles).points()

        self.assertEqual([x for x, _ in points], sorted(x for x, _ in points))
        self.assertTrue(all(x >= 0 and y > 0 for x, y in points))
        self.assertAlmostEqual(area_under(points), 1.0, delta=0.05)
        self.assertLessEqual(len(points), benchmarks.CURVE_POINTS + 5)

    def test_the_ups_and_downs_of_a_few_hundred_buildings_are_not_drawn_as_peaks(self):
        # Retail Store's percentiles rise unevenly, which cubic interpolation alone makes into two peaks
        retail = found(kind_of("Retail Store"))
        points = benchmarks.Curve(retail.row.percentiles).points()

        self.assertEqual(peaks(points), 1)

        single = total = 0
        for dataset in SITE_EUI_DATASETS:
            for data_row in benchmarks.rows_of(dataset).values():
                if benchmarks.usable(data_row):
                    total += 1
                    single += peaks(benchmarks.Curve(data_row.percentiles).points()) == 1
        self.assertGreater(single / total, 0.94, f"{single} of {total} rows")

    def test_the_curve_never_goes_below_zero_eui(self):
        points = benchmarks.Curve((1.0, 10.0, 20.0, 40.0, 90.0)).points()  # a left tail that would go below zero

        self.assertTrue(all(x >= 0 for x, _ in points))


class IntentTests(SimpleTestCase):
    def test_a_question_about_where_buildings_sit_among_similar_ones_is_seen(self):
        for question in (
            QUESTION,
            "How does this building compare with similar buildings?",
            BENCHMARK_QUESTION,
            "How do my buildings compare with ENERGY STAR benchmarks for their property types?",
            "Show my buildings on the ENERGY STAR Data Explorer distributions",
            "where do my buildings sit among similar buildings of each property type",
            "How do my buildings rank within their property type?",
            "Where do my offices stand within their peer group?",
        ):
            with self.subTest(question=question):
                self.assertTrue(benchmarks.benchmark_intent(question))

    def test_the_questions_of_other_kinds_are_not_taken_for_it(self):
        for question in (
            "Which buildings have EUI > 100?",
            "Which buildings have ENERGY STAR score over 75?",
            "Which buildings are in the top 10% for ENERGY STAR score?",
            "Plot site EUI over the cycles",
            "Give me a breakdown of property types at each access level",
            "What heating and cooling systems does this building have?",
            "Which buildings are larger than 1,000,000 sqft?",
            "Which buildings rank highest within Denver by site EUI?",
        ):
            with self.subTest(question=question):
                self.assertFalse(benchmarks.benchmark_intent(question))

    def test_the_catalogs_benchmark_questions_are_all_seen_and_checked_without_a_model(self):
        catalog = load_catalog()
        asked = [question for question in catalog.questions if question.intent == "benchmark"]
        self.assertGreaterEqual(len(asked), 2)
        self.assertEqual({question.agent for question in asked}, {"inventory", "property"})

        outcomes = catalog_eval.evaluate(asked, planner=mock.Mock(side_effect=AssertionError("no plan")), include_planned=True)

        self.assertEqual([outcome.state for outcome in outcomes], [catalog_eval.PASS] * len(outcomes), outcomes)


class PropertyBenchmarkTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("agent_benchmarks@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "agent-benchmarks-org")
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))

    def view(self, **state):
        state = {"property_type": "Office", "site_eui": 48.8, "gross_floor_area": 250_000, "year_built": 1985, **state}
        built = FakePropertyStateFactory(organization=self.org).get_property_state(**state)
        return FakePropertyViewFactory(organization=self.org).get_property_view(
            prprty=FakePropertyFactory(organization=self.org).get_property(), cycle=self.cycle, state=built
        )

    def ask(self, view, question=QUESTION):
        llm = FakeLLM()
        return list(PropertyAgent(llm).ask(view, question, [])), llm

    def test_the_curve_of_buildings_like_it_and_where_it_sits_are_shown_without_a_model(self):
        events, llm = self.ask(self.view())

        (event,) = of_type(events, "distribution")
        match = found(OFFICE, "200,000 - 499,999", "1980-1999")
        self.assertEqual(
            (event["title"], event["metric"], event["unit"], event["histogram"], event["buildings"]),
            ("Office", "Site EUI", "kBtu/ft²/year", None, None),
        )
        self.assertEqual(
            event["percentiles"],
            {str(percent): benchmarks.rounded(value) for percent, value in zip(benchmarks.PERCENTS, match.row.percentiles, strict=True)},
        )
        self.assertEqual(event["benchmark"]["compared_with"], "Office buildings of 200,000 - 499,999 ft², built 1980-1999")
        self.assertEqual((event["benchmark"]["level"], event["benchmark"]["relaxed"]), ("subcategory", []))
        self.assertEqual(len(event["x"]), len(event["density"]))
        self.assertEqual(event["x"], sorted(event["x"]))
        self.assertEqual(event["marker"]["value"], 48.8)
        self.assertAlmostEqual(event["marker"]["percentile"], benchmarks.Curve(match.row.percentiles).percentile_of(48.8), places=1)
        self.assertEqual((events[-1]["type"], of_type(events, "sources")), ("done", []))
        self.assertEqual((llm.chat_calls, llm.stream_calls), ([], []))
        json.dumps(events)  # all of it can be streamed

    def test_what_it_shows_is_written_by_seed(self):
        events, _ = self.ask(self.view())

        text = text_of(events)
        self.assertIn("This property's site EUI is 48.8 kBtu/ft²/year, higher than about", text)
        self.assertIn("of Office buildings of 200,000 - 499,999 ft², built 1980-1999 (", text)
        self.assertIn("ENERGY STAR Data Explorer, 2023)", text)
        self.assertIn("Climate zone and weekly hours are not used", text)

    def test_a_building_below_the_middle_is_said_to_be_lower_than_the_buildings_above_it(self):
        events, _ = self.ask(self.view(site_eui=20))

        self.assertRegex(text_of(events), r"site EUI is 20 kBtu/ft²/year, lower than (about \d+%|more than 99%) of ")

    def test_a_property_type_the_data_has_no_distribution_for_is_said_and_never_compared_with_another(self):
        events, _ = self.ask(self.view(property_type="Lighthouse"))

        self.assertEqual(of_type(events, "distribution"), [])
        text = text_of(events)
        self.assertIn("no distribution for the property type “Lighthouse”", text)
        self.assertIn("does not compare a building with another type", text)
        self.assertEqual(events[-1]["type"], "done")

    def test_what_a_building_lacks_is_said(self):
        for state, wanted in (({"site_eui": None}, "has no site EUI"), ({"property_type": None}, "has no property type")):
            with self.subTest(state=state):
                events, _ = self.ask(self.view(**state))
                self.assertEqual(of_type(events, "distribution"), [])
                self.assertIn(wanted, text_of(events))

    def test_a_size_or_age_the_data_has_too_few_of_is_left_out_and_said(self):
        events, _ = self.ask(self.view(property_type="Fire Station", gross_floor_area=900_000, year_built=2015))

        (event,) = of_type(events, "distribution")
        self.assertTrue(event["benchmark"]["relaxed"])
        self.assertIn("so every ", text_of(events))

    def test_the_curve_and_the_building_are_in_the_organizations_units(self):
        Organization.objects.filter(pk=self.org.pk).update(display_units_area="m**2", display_units_eui="kWh/m**2/year")
        self.org.refresh_from_db()
        view = self.view(gross_floor_area=250_000 / 10.7639104167)  # about 250,000 ft² in the unit the building is stored in

        events, _ = self.ask(view)

        (event,) = of_type(events, "distribution")
        match = found(OFFICE, "200,000 - 499,999", "1980-1999")
        factor = 3.15459  # kWh/m²/year in a kBtu/ft²/year
        self.assertEqual(event["unit"], "kWh/m²/year")
        self.assertAlmostEqual(event["percentiles"]["50"] / match.row.percentiles[2], factor, places=3)
        self.assertAlmostEqual(event["marker"]["value"] / 48.8, 1, places=2)  # the value as the organization shows it
        self.assertAlmostEqual(
            event["marker"]["percentile"], benchmarks.Curve(match.row.percentiles).percentile_of(event["marker"]["value"] / factor), delta=1
        )
        self.assertAlmostEqual(
            area_under(zip(event["x"], event["density"], strict=True)), 1.0, delta=0.05
        )  # still a density, in the other unit


class PortfolioBenchmarkTests(ReportBuildingsTestCase):
    """The twelve buildings of the report tests, given site EUIs"""

    EUIS = {"A1": 40, "A2": 60, "A3": 55, "B1": 120, "B2": 70, "N1": 30, "N2": 80, "G1": 90, "G2": 95, "H1": 110, "R1": 150, "B3": 50}

    def setUp(self):
        super().setUp()
        for state in PropertyState.objects.filter(organization=self.org):
            state.site_eui = self.EUIS[state.property_name]
            state.save()
        cache.clear()
        self.addCleanup(cache.clear)

    def ask_benchmark(self, ali=None, suggest=False, **llm_options):
        llm = FakeLLM(**llm_options)
        events = list(OrgAgent(llm).ask(self.org, ali or self.org.root, self.cycle, BENCHMARK_QUESTION, [], suggest=suggest))
        return events, llm

    def test_each_property_type_the_data_has_is_drawn_with_the_buildings_among_it_and_no_model_plans_it(self):
        events, llm = self.ask_benchmark()

        drawn = {event["title"]: event for event in of_type(events, "distribution")}
        # Office, office and Office are one type; Retail is a category; Offices and the multifamily spellings are not in the data
        self.assertEqual({title: event["buildings"]["count"] for title, event in drawn.items()}, {"Office": 4, "Retail": 2, "Hotel": 1})
        self.assertEqual(llm.chat_calls, [])
        self.assertEqual(events[-1]["type"], "done")
        json.dumps(events)

    def test_the_buildings_are_binned_against_the_curve_and_none_is_lost(self):
        events, _ = self.ask_benchmark()

        for event in of_type(events, "distribution"):
            histogram = event["histogram"]
            self.assertEqual(len(histogram["edges"]), len(histogram["density"]) + 1)
            width = histogram["edges"][1] - histogram["edges"][0]
            inside = sum(density * width for density in histogram["density"])
            share_above = histogram["above"] / event["buildings"]["count"]
            self.assertAlmostEqual(inside + share_above, 1, places=3, msg=event["title"])
            self.assertIsNone(event["marker"])

    def test_the_median_of_the_buildings_and_the_share_above_the_benchmark_median_are_given(self):
        events, _ = self.ask_benchmark()

        office = next(event for event in of_type(events, "distribution") if event["title"] == "Office")
        median = office["percentiles"]["50"]
        self.assertEqual(office["buildings"]["median"], 50.0)  # of A1 40, A2 60, B1 120 and N1 30: between 40 and 60
        self.assertEqual(office["buildings"]["above_median"], sum(1 for value in (40, 60, 120, 30) if value > median) / 4)

    def test_the_summary_says_where_the_buildings_are_and_which_were_left_out_and_why(self):
        self.add_building("L1", "Lighthouse", self.org.root, 1_000, site_eui=50)

        events, _ = self.ask_benchmark()

        text = text_of(events)
        self.assertIn("- **Office** (4 buildings): their median site EUI is 50 kBtu/ft²/year, against", text)
        self.assertIn("- **Retail** (2 buildings)", text)
        self.assertIn("buildings are of types the data has no distribution for: ", text)
        self.assertIn("Offices (1)", text)  # a plural is not the type
        self.assertIn("Multi-family (1)", text)
        self.assertIn("…; 1 have no property type", text)  # the first few are named, not all

    def test_only_the_buildings_a_user_may_see_are_placed(self):
        events, _ = self.ask_benchmark(ali=self.child)

        drawn = {event["title"]: event["buildings"]["count"] for event in of_type(events, "distribution")}
        self.assertEqual(drawn, {"Office": 3, "Retail": 1})  # not North's, or the ones above the levels

    def test_a_building_without_a_site_eui_is_left_out_and_said(self):
        state = PropertyState.objects.get(organization=self.org, property_name="A1")
        state.site_eui = None
        state.save()

        events, _ = self.ask_benchmark()

        self.assertEqual(next(event for event in of_type(events, "distribution") if event["title"] == "Office")["buildings"]["count"], 3)
        self.assertIn("1 have no site EUI", text_of(events))

    def test_it_says_that_it_covers_all_the_buildings_whatever_the_question_asks(self):
        question = "Which offices over 100,000 sqft are above the national median?"
        events = list(OrgAgent(FakeLLM()).ask(self.org, self.org.root, self.cycle, question, []))

        text = text_of(events)
        self.assertIn("compares all the buildings in the cycle that you can see (12)", text)
        self.assertIn("Conditions in the question or in an earlier answer, such as a type, size or place, are not applied", text)

    def test_nothing_to_place_is_said(self):
        PropertyState.objects.filter(organization=self.org).update(site_eui=None)

        events, _ = self.ask_benchmark()

        self.assertEqual(of_type(events, "distribution"), [])
        self.assertIn("None of the buildings can be placed", text_of(events))
        self.assertEqual(events[-1]["type"], "done")

    def test_the_most_common_types_are_drawn_and_the_others_counted(self):
        types = [name for name in benchmarks.CATEGORY_OF if name not in ("Office", "Other")][: peers.MAX_TYPES + 2]
        for number, name in enumerate(types):
            self.add_building(f"T{number}", name, self.org.root, 10_000, site_eui=50)

        events, _ = self.ask_benchmark()

        self.assertEqual(len(of_type(events, "distribution")), peers.MAX_TYPES)
        self.assertIn("more property types are not drawn", text_of(events))

    def test_a_list_that_narrows_the_buildings_is_said_and_only_its_buildings_are_placed(self):
        # the buildings over 100,000 sqft: A1 (Office), A3 (Offices, not a type of the data), B1 (Office), N1 (office) and H1 (Hotel)
        in_list = ListScope.parse(
            {"filters": {f"gross_floor_area_{self.gfa.id}": {"filterType": "number", "type": "greaterThan", "filter": 100_000}}}
        )

        events = list(OrgAgent(FakeLLM()).ask(self.org, self.org.root, self.cycle, BENCHMARK_QUESTION, [], in_list=in_list))

        office = next(event for event in of_type(events, "distribution") if event["title"] == "Office")
        self.assertEqual(office["buildings"]["count"], 3)  # A1, B1 and N1, not A2 (50,000 sqft)
        self.assertEqual([event["title"] for event in of_type(events, "distribution")], ["Office", "Hotel"])
        self.assertTrue(text_of(events).startswith("This compares all the buildings in the list (5)"), text_of(events)[:80])

    def test_follow_up_questions_follow_it_when_asked_for(self):
        reply = "filter | | Which buildings have site EUI > 100 and a year built < 1980?"
        events, _ = self.ask_benchmark(chat_replies=[reply], suggest=True)

        self.assertEqual([event["type"] for event in events][-2:], ["done", "suggestions"])


class StarterTests(ReportBuildingsTestCase):
    def setUp(self):
        super().setUp()
        PropertyState.objects.filter(organization=self.org).update(site_eui=None)
        cache.clear()
        self.addCleanup(cache.clear)

    def insight(self):
        return insight_of(self.org, self.org.root, self.cycle, property_columns(self.org.id))

    def test_the_benchmark_question_is_a_starter_when_enough_buildings_can_be_placed(self):
        self.assertNotIn(BENCHMARK_QUESTION, starters(self.insight()), "no building has a site EUI")

        PropertyState.objects.filter(organization=self.org, property_type__in=["Office", "office"]).update(site_eui=50)
        insight = self.insight()
        self.assertTrue(insight.has("benchmark"))
        self.assertIn(BENCHMARK_QUESTION, starters(insight))

    def test_buildings_of_types_the_data_has_nothing_for_do_not_count(self):
        PropertyState.objects.filter(organization=self.org, property_type__in=["Hotel", "Multi-family", "Multifamily"]).update(site_eui=80)

        self.assertFalse(self.insight().has("benchmark"))

    def test_the_starter_needs_the_fact_and_nothing_else(self):
        self.assertIn(BENCHMARK_QUESTION, starters(Insight(10, frozenset({"benchmark"}))))
        self.assertNotIn(BENCHMARK_QUESTION, starters(Insight(10, frozenset({"column:site_eui", "column:property_type"}))))
