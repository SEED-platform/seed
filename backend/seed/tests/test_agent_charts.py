"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Questions about one property that ask for a value to be plotted over the cycles the property is in
"""

import json
from datetime import date

from django.test import SimpleTestCase, TestCase

from seed.agent import charts
from seed.agent.columns import display_unit_label, property_columns
from seed.agent.llm import AgentLLMError
from seed.agent.property_agent import PropertyAgent
from seed.models import Column, Cycle, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.utils.organizations import create_organization


def column(name, display_name, number):
    return {"name": f"{name}_{number}", "column_name": name, "display_name": display_name}


class DownModelLLM(FakeLLM):
    """A model server that cannot be reached"""

    def chat(self, messages, **kwargs):
        self.chat_calls.append(messages)
        raise AgentLLMError("down")


class ChartIntentTests(SimpleTestCase):
    def test_a_question_that_says_to_plot_is_a_plot(self):
        for question in (
            "Plot site EUI over the cycles",
            "can you chart the gross floor area",
            "Graph EUI over time",
            "visualise source eui",
            "show me the trend in floor area",
        ):
            with self.subTest(question=question):
                self.assertEqual(charts.chart_intent(question), charts.PLOT)

    def test_a_question_about_values_over_time_may_be_about_anything(self):
        for question in ("How has site EUI changed over time?", "What was the floor area in each cycle?", "Show the history of repairs"):
            with self.subTest(question=question):
                self.assertEqual(charts.chart_intent(question), charts.TIME)

    def test_other_questions_are_not_about_charts(self):
        for question in (
            "What heating systems does this building have?",
            "What are the gross floor area and year built?",
            "Summarize the audit",
        ):
            with self.subTest(question=question):
                self.assertIsNone(charts.chart_intent(question))


class ChartFieldTests(SimpleTestCase):
    columns = (column("site_eui", "Site EUI", 1), column("site_eui_weather_normalized", "Weather Normalized Site EUI", 2))

    def test_the_models_fields_are_only_those_it_was_offered_and_each_once(self):
        offered = {item["name"]: item for item in self.columns}
        reply = 'Here: {"fields": ["site_eui_1", "invented_9", "site_eui_1", 7, ["site_eui_1"], "site_eui_weather_normalized_2"]}'
        chosen = charts.parse_fields(reply, offered) or []
        self.assertEqual([item["name"] for item in chosen], ["site_eui_1", "site_eui_weather_normalized_2"])

    def test_a_reply_that_is_not_fields_is_none(self):
        for reply in ("no json", '{"other": []}', '{"fields": "site_eui_1"}', "{"):
            with self.subTest(reply=reply):
                self.assertIsNone(charts.parse_fields(reply, {"site_eui_1": self.columns[0]}))

    def test_no_more_than_the_most_fields_are_charted(self):
        offered = {f"f_{number}": column("f", f"Field {number}", number) | {"name": f"f_{number}"} for number in range(6)}
        reply = json.dumps({"fields": list(offered)})
        self.assertEqual(len(charts.parse_fields(reply, offered) or []), charts.MAX_FIELDS)

    def test_the_fields_a_question_names_are_found_without_the_model(self):
        names = [item["display_name"] for item in charts.mentioned_fields("Plot site EUI and then the year built", self.columns)]
        self.assertEqual(names, ["Site EUI"])  # not the weather normalized one, which the question does not name

    def test_a_name_inside_a_longer_name_is_not_counted_when_the_longer_is_named(self):
        names = [item["display_name"] for item in charts.mentioned_fields("chart weather normalized site eui", self.columns)]
        self.assertEqual(names, ["Weather Normalized Site EUI"])

    def test_names_are_found_in_the_order_of_the_question(self):
        columns = [column("gross_floor_area", "Gross Floor Area", 3), *self.columns]
        names = [item["display_name"] for item in charts.mentioned_fields("plot gross floor area, then site eui", columns)]
        self.assertEqual(names, ["Gross Floor Area", "Site EUI"])

    def test_part_of_a_word_is_not_a_name(self):
        self.assertEqual(charts.mentioned_fields("plot the website eui", self.columns), [])


class ChartTextTests(SimpleTestCase):
    def chart(self, values, unit="kBtu/ft²/yr"):
        points = [
            {"cycle_id": number, "cycle": str(2020 + number), "start": f"{2020 + number}-01-01", "value": value}
            for number, value in enumerate(values, 1)
        ]
        return {"field": "Site EUI", "field_id": "site_eui_1", "unit": unit, "points": points}

    def test_numbers_are_grouped_and_have_no_decimals_they_do_not_need(self):
        self.assertEqual(
            [charts.shown(value) for value in (1234567.0, 80.5, 80.125, 0.0, -0.001)], ["1,234,567", "80.5", "80.12", "0", "0"]
        )

    def test_the_summary_gives_the_first_and_last_values_the_change_and_the_extremes(self):
        text = charts.chart_summary(self.chart([100.0, 80.0, 90.0]))
        self.assertEqual(
            text,
            "Site EUI went from 100 kBtu/ft²/yr in 2021 to 90 kBtu/ft²/yr in 2023 (-10.0%). It was lowest in 2022 (80) and highest in 2021 (100).",
        )

    def test_a_cycle_without_a_value_is_said_and_does_not_count(self):
        text = charts.chart_summary(self.chart([None, 50.0, None, 60.0]))
        self.assertIn("went from 50 kBtu/ft²/yr in 2022 to 60 kBtu/ft²/yr in 2024 (+20.0%)", text)
        self.assertTrue(text.endswith("It has no value in 2021 and 2023."))

    def test_a_value_that_is_the_lowest_or_highest_in_several_cycles_names_them_all(self):
        text = charts.chart_summary(self.chart([50.0, 60.0, 60.0, 55.0, 50.0]))
        self.assertIn("It was lowest in 2021 and 2025 (50) and highest in 2022 and 2023 (60).", text)
        self.assertIn("lowest in 2021, 2022 and 2023 (1)", charts.chart_summary(self.chart([1.0, 1.0, 1.0, 9.0])))

    def test_a_value_that_never_changes_says_so_without_a_change(self):
        text = charts.chart_summary(self.chart([7.0, None, 7.0]))
        self.assertEqual(text, "Site EUI was 7 kBtu/ft²/yr in 2021 and 2023. It has no value in 2022.")

    def test_one_value_is_not_a_change(self):
        self.assertEqual(
            charts.chart_summary(self.chart([None, 50.0], unit="")),
            "Site EUI has a value in one cycle only: 50 in 2022. It has no value in 2021.",
        )

    def test_there_is_no_percentage_when_the_first_value_is_zero(self):
        self.assertNotIn("%", charts.chart_summary(self.chart([0.0, 5.0])))

    def test_only_finite_numbers_are_values(self):
        self.assertEqual(
            [charts.to_number(value) for value in (3, 2.5, "7.5", True, None, "n/a", float("nan"), float("inf"))],
            [3.0, 2.5, 7.5, None, None, None, None, None],
        )


class PropertyChartTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("agent_charts@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "agent-charts-org")
        self.cycles = [
            Cycle.objects.create(organization=self.org, name=str(year), start=date(year, 1, 1), end=date(year, 12, 31))
            for year in (2023, 2021, 2022)  # not in order of time
        ]
        self.property_id = self.add_property({2021: (100.0, 50_000), 2022: (None, 52_000), 2023: (80.0, 52_000)})
        self.view = next(view for view in self.views_of(self.property_id) if view.cycle.name == "2023")
        self.eui = f"site_eui_{Column.objects.get(organization=self.org, table_name='PropertyState', column_name='site_eui').id}"
        self.area = (
            f"gross_floor_area_{Column.objects.get(organization=self.org, table_name='PropertyState', column_name='gross_floor_area').id}"
        )

    def add_property(self, by_year):
        prprty = FakePropertyFactory(organization=self.org).get_property()
        for cycle in self.cycles:
            if cycle.start.year not in by_year:
                continue
            eui, area = by_year[cycle.start.year]
            state = FakePropertyStateFactory(organization=self.org).get_property_state(site_eui=eui, gross_floor_area=area)
            FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=cycle, state=state)
        return prprty.id

    @staticmethod
    def views_of(property_id):
        return list(charts.PropertyView.objects.filter(property_id=property_id).select_related("cycle"))

    def ask(self, question, *replies, llm=None, view=None):
        llm = llm or FakeLLM(chat_replies=list(replies))
        return list(PropertyAgent(llm).ask(view or self.view, question, [])), llm

    @staticmethod
    def of_type(events, kind):
        return [event for event in events if event["type"] == kind]

    def test_a_value_is_plotted_over_the_cycles_of_the_property_earliest_first(self):
        events, _ = self.ask("Plot site EUI over the cycles", json.dumps({"fields": [self.eui]}))

        (chart,) = self.of_type(events, "chart")
        self.assertEqual((chart["field"], chart["field_id"]), ("Site EUI", self.eui))
        self.assertEqual(
            [(point["cycle"], point["start"], point["value"]) for point in chart["points"]],
            [
                ("2021", "2021-01-01", 100.0),
                ("2022", "2022-01-01", None),
                ("2023", "2023-01-01", 80.0),
            ],
        )
        self.assertEqual(
            chart["unit"], display_unit_label(self.org, next(item for item in property_columns(self.org.id) if item["name"] == self.eui))
        )
        self.assertEqual(events[-1]["type"], "done")
        json.dumps(events)  # all of it can be streamed

    def test_what_the_values_show_is_written_by_seed_and_the_answer_does_not_search_the_sources(self):
        events, llm = self.ask("Plot site EUI over the cycles", json.dumps({"fields": [self.eui]}))

        text = "".join(event["text"] for event in self.of_type(events, "token"))
        self.assertIn("Site EUI went from 100", text)
        self.assertIn("in 2021 to 80", text)
        self.assertIn("(-20.0%)", text)
        self.assertTrue(text.endswith("It has no value in 2022."))
        self.assertEqual(self.of_type(events, "sources"), [])
        self.assertEqual(llm.stream_calls, [])  # the model wrote none of it
        self.assertEqual(len(llm.chat_calls), 1)  # and only chose the field
        self.assertIn(f"- {self.eui}: Site EUI", llm.chat_calls[0][-1]["content"])

    def test_several_values_are_each_plotted(self):
        events, _ = self.ask("Chart EUI and square footage over time", json.dumps({"fields": [self.eui, self.area]}))

        self.assertEqual([chart["field"] for chart in self.of_type(events, "chart")], ["Site EUI", "Gross Floor Area"])
        self.assertEqual([point["value"] for point in self.of_type(events, "chart")[1]["points"]], [50_000, 52_000, 52_000])
        self.assertEqual(len(self.of_type(events, "token")), 1)

    def test_a_field_the_model_was_not_offered_is_ignored_and_the_names_in_the_question_are_used(self):
        events, _ = self.ask("Plot gross floor area over time", json.dumps({"fields": ["invented_9"]}))

        self.assertEqual([chart["field_id"] for chart in self.of_type(events, "chart")], [self.area])

    def test_a_model_that_cannot_be_reached_still_plots_the_values_the_question_names(self):
        events, _ = self.ask("Plot site EUI over time", llm=DownModelLLM())

        self.assertEqual([chart["field_id"] for chart in self.of_type(events, "chart")], [self.eui])
        self.assertEqual(self.of_type(events, "error"), [])

    def test_a_request_to_plot_that_names_no_field_says_how_to_ask(self):
        events, llm = self.ask("Plot the zzz over time", json.dumps({"fields": []}))

        self.assertEqual(self.of_type(events, "chart"), [])
        self.assertEqual("".join(event["text"] for event in self.of_type(events, "token")), charts.NO_FIELD)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(llm.stream_calls, [])

    def test_a_question_that_only_says_over_time_is_answered_from_the_sources_when_it_names_no_field(self):
        rewrite = '{"question": "What was done over time?", "queries": ["work"]}'
        events, llm = self.ask("What work was done over time?", json.dumps({"fields": []}), rewrite)

        self.assertEqual(self.of_type(events, "chart"), [])
        self.assertEqual(len(self.of_type(events, "sources")), 1)
        self.assertEqual(len(llm.stream_calls), 1)

    def test_a_value_the_property_never_has_is_not_plotted_and_the_answer_says_so(self):
        eui_less = self.add_property({2021: (None, 1), 2022: (None, 1), 2023: (None, 1)})
        view = next(view for view in self.views_of(eui_less) if view.cycle.name == "2023")

        events, _ = self.ask("Plot site EUI over time", json.dumps({"fields": [self.eui]}), view=view)

        self.assertEqual(self.of_type(events, "chart"), [])
        self.assertIn(
            "Site EUI has no value in any cycle of this property.", "".join(event["text"] for event in self.of_type(events, "token"))
        )

    def test_only_the_cycles_of_the_property_are_plotted(self):
        other = self.add_property({2021: (999.0, 1)})
        self.assertNotEqual(other, self.property_id)

        (chart,) = self.of_type(self.ask("Plot site EUI over the cycles", json.dumps({"fields": [self.eui]}))[0], "chart")

        self.assertNotIn(999.0, [point["value"] for point in chart["points"]])

    def test_a_property_in_one_cycle_is_plotted_with_a_note_that_it_is_one(self):
        single = self.add_property({2023: (70.0, 1)})
        view = next(iter(self.views_of(single)))

        events, _ = self.ask("Plot site EUI over time", json.dumps({"fields": [self.eui]}), view=view)

        (chart,) = self.of_type(events, "chart")
        self.assertEqual([point["value"] for point in chart["points"]], [70.0])
        self.assertIn("a value in one cycle only", "".join(event["text"] for event in self.of_type(events, "token")))

    def test_a_question_that_is_not_about_a_chart_never_asks_the_model_for_fields(self):
        _, llm = self.ask("What boiler is installed?", '{"question": "What boiler is installed?", "queries": ["boiler"]}')

        self.assertIn("prepare searches", llm.chat_calls[0][0]["content"])
        self.assertEqual(len(llm.chat_calls), 1)
