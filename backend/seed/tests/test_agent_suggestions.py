"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Follow-up questions offered after an answer about the buildings of an inventory
"""

import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent import suggestions
from seed.agent.columns import property_columns
from seed.agent.coverage import Insight
from seed.agent.llm import AgentLLMError
from seed.agent.org_agent import OrgAgent
from seed.models import Element, Meter, MeterReading, PropertyState, PropertyView
from seed.test_helpers.fake import FakeElementFactory
from seed.tests.test_agent import FakeLLM, monthly, read_events
from seed.tests.test_agent_reports import ReportBuildingsTestCase


def reply(*questions):
    """A model's reply: a line of "kind | field | question" for each of the (text, kind, field)"""
    return "\n".join(f"{kind} | {field} | {text}" for text, kind, field in questions)


FILTER = ("Which buildings have a gross floor area over 100,000 sqft and a site EUI over 100?", "filter", "")
REPORT = ("Give me a breakdown of property types at each access level", "report", "Property Type")
SEARCH = ("Which buildings have boilers?", "search", "")
QUESTIONS = reply(FILTER, REPORT, SEARCH)
TEXT = ["Property Type"]


class FollowUpLLM(FakeLLM):
    """A model that answers the plan and the summary, then fails when asked for follow-up questions"""

    def chat(self, messages, **kwargs):
        if len(self.chat_calls) >= 1:
            self.chat_calls.append(messages)
            raise AgentLLMError("down")
        return super().chat(messages, **kwargs)


class ParseQuestionsTests(SimpleTestCase):
    def parse(self, *questions, asked=(), text=TEXT, insight=None):
        return suggestions.parse_questions(reply(*questions), asked, text, insight)

    def test_the_questions_of_a_reply_are_kept_in_order(self):
        self.assertEqual(
            suggestions.parse_questions(f"Here you are:\n{QUESTIONS}\nEnjoy.", [], TEXT),
            [
                "Which buildings have a gross floor area over 100,000 sqft and a site EUI over 100?",
                "Give me a breakdown of property types at each access level",
                "Which buildings have boilers?",
            ],
        )

    def test_bullets_numbers_quotes_and_spaces_around_a_line_are_ignored(self):
        text = (
            '1. search | | "Which buildings have boilers?"  \n'
            "- filter|  | Which buildings have site EUI > 100 ?\n"
            " * report | Property Type | List inconsistencies in property type"
        )
        self.assertEqual(
            suggestions.parse_questions(text, [], TEXT),
            ["Which buildings have boilers?", "Which buildings have site EUI > 100 ?", "List inconsistencies in property type"],
        )

    def test_a_line_that_is_not_in_the_form_is_left_out_and_does_not_spoil_the_others(self):
        text = (
            "I suggest these questions:\n"
            "search | | Which buildings have boilers?\n"
            "search | Which buildings have chillers?\n"  # a field is missing
            "chart | | Which buildings have heat pumps?\n"  # not a kind
            "\n"
            "filter | | Which buildings have site EUI > 100?"
        )
        self.assertEqual(
            suggestions.parse_questions(text, [], TEXT), ["Which buildings have boilers?", "Which buildings have site EUI > 100?"]
        )

    def test_a_question_with_a_bar_in_it_is_kept_whole(self):
        self.assertEqual(
            suggestions.parse_questions("filter | | Which buildings have site EUI > 100 | or a year built < 1980?", [], TEXT),
            ["Which buildings have site EUI > 100 | or a year built < 1980?"],
        )

    def test_no_more_than_the_most_are_kept(self):
        many = [(f"Which buildings have a value of {number}?", "filter", "") for number in range(8)]
        self.assertEqual(len(self.parse(*many)), suggestions.MAX_SUGGESTIONS)

    def test_a_question_that_was_asked_or_is_repeated_is_left_out_whatever_its_case_and_ending(self):
        repeated = [
            ("Which buildings have boilers", "search", ""),
            ("WHICH BUILDINGS HAVE BOILERS?", "search", ""),
            ("Which buildings have chillers?", "search", ""),
        ]
        self.assertEqual(self.parse(*repeated, asked=["which buildings have boilers?  "]), ["Which buildings have chillers?"])
        self.assertEqual(self.parse(*repeated), ["Which buildings have boilers", "Which buildings have chillers?"])

    def test_text_that_is_not_a_short_question_is_left_out_and_spaces_are_tidied(self):
        long = "x" * (suggestions.MAX_QUESTION_CHARS + 1)
        questions = [("  Which   buildings\thave boilers?  ", "search", ""), ("Hi", "search", ""), (long, "search", "")]
        self.assertEqual(self.parse(*questions), ["Which buildings have boilers?"])

    def test_a_report_must_be_on_a_text_field_that_the_question_names(self):
        on_text = ("List inconsistencies in property type across all the access levels", "report", "property type")
        on_number = ("List inconsistencies in Occupied Floor Area across all the access levels", "report", "Occupied Floor Area")
        unnamed = ("Give me a breakdown at each access level", "report", "Property Type")
        another = ("Give me a breakdown of Property Type at each access level", "report", "Property Name")
        no_field = ("Give me a breakdown of property types at each access level", "report", "")

        self.assertEqual(self.parse(on_text, on_number, unnamed, another, no_field), [on_text[0]])

    def test_only_a_report_is_about_a_breakdown_or_inconsistent_values(self):
        asked_as_filters = [
            ("Which buildings have inconsistent property types?", "filter", ""),
            ("Which buildings have a Property Type mismatch across access levels?", "search", ""),
            ("Which buildings have a breakdown by site?", "filter", ""),
        ]
        self.assertEqual(self.parse(*asked_as_filters), [])

    def test_a_reply_that_is_not_questions_gives_none(self):
        for text in ("no questions", '{"questions": ["Which buildings have boilers?"]}', "", "|||", "search | |"):
            with self.subTest(reply=text):
                self.assertEqual(suggestions.parse_questions(text, [], TEXT), [])

    def test_a_plural_or_other_case_still_names_the_field(self):
        self.assertLessEqual(suggestions.words_of("Property Type"), suggestions.words_of("a breakdown of PROPERTY TYPES"))
        self.assertFalse(suggestions.words_of("Property Type") <= suggestions.words_of("a breakdown of property names"))


class InsightLimitsTests(SimpleTestCase):
    """What the buildings have the data for, which a suggestion must not go beyond"""

    METERED = ("Which buildings have large summer energy use?", "filter", "")
    CHILLERS = ("Which buildings have chillers?", "search", "")
    CHILLER_FILTER = ("Which buildings have chillers and site EUI over 100?", "filter", "")

    def parse(self, *questions, insight):
        return suggestions.parse_questions(reply(*questions), [], TEXT, insight)

    def test_a_question_about_energy_use_needs_buildings_with_meter_readings(self):
        asked = (
            ("Which buildings have large winter energy use?", "filter", ""),
            ("Which buildings have energy use over 1,000?", "filter", ""),
        )
        without = Insight(12, frozenset({"access_levels"}))
        self.assertEqual(self.parse(self.METERED, *asked, FILTER, insight=without), [FILTER[0]])
        with_meters = Insight(12, frozenset({"access_levels", "meters"}))
        self.assertEqual(len(self.parse(self.METERED, *asked, FILTER, insight=with_meters)), 3)

    def test_a_search_must_be_about_equipment_the_records_mention(self):
        boilers = Insight(12, frozenset({"equipment:boilers"}), ("boilers",))
        self.assertEqual(self.parse(SEARCH, self.CHILLERS, insight=boilers), [SEARCH[0]])
        self.assertEqual(self.parse(SEARCH, self.CHILLERS, insight=Insight(12)), [])

    def test_a_filter_may_not_name_equipment_that_no_record_mentions_either(self):
        boilers = Insight(12, frozenset({"equipment:boilers"}), ("boilers",))
        self.assertEqual(self.parse(self.CHILLER_FILTER, FILTER, insight=boilers), [FILTER[0]])

    def test_a_search_about_several_things_needs_one_of_them(self):
        both = ("Which buildings have boilers or chillers?", "search", "")
        self.assertEqual(self.parse(both, insight=Insight(12, frozenset({"equipment:boilers"}), ("boilers",))), [both[0]])
        self.assertEqual(self.parse(both, insight=Insight(12)), [])

    def test_a_report_needs_access_levels_to_report_by(self):
        self.assertEqual(self.parse(REPORT, FILTER, insight=Insight(12)), [FILTER[0]])
        self.assertEqual(len(self.parse(REPORT, FILTER, insight=Insight(12, frozenset({"access_levels"})))), 2)

    def test_the_model_is_only_shown_examples_of_what_the_buildings_have_the_data_for(self):
        everything = Insight(
            12,
            frozenset({"meters", "access_levels", "equipment:boilers", "column:source_eui", "column:property_type", "column:site_eui"}),
            ("boilers",),
        )
        prompt = suggestions.system_prompt(everything)
        for shown in ("summer energy use", "have boilers", "breakdown of property types", "source EUI > 150"):
            self.assertIn(shown, prompt)
        self.assertIn("found in the records: boilers", prompt)

        bare = suggestions.system_prompt(Insight(12))
        for hidden in ("summer energy", "boilers", "breakdown", "inconsistencies", "source EUI", "report"):
            self.assertNotIn(hidden, bare)
        self.assertIn("Never ask about energy use", bare)
        self.assertIn("Never ask which buildings have a kind of equipment", bare)
        self.assertIn("The kind is filter", bare)

    def test_without_an_insight_the_prompt_is_as_it_was(self):
        prompt = suggestions.system_prompt()
        for shown in ("summer energy use", "have boilers", "breakdown of property types", "inconsistencies"):
            self.assertIn(shown, prompt)
        self.assertNotIn("Never ask", prompt)


class FollowUpTests(ReportBuildingsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        views = {view.state.property_name: view for view in PropertyView.objects.filter(property__organization=self.org)}
        for name in ("A1", "A2", "A3"):
            FakeElementFactory(organization=self.org).get_element(property=views[name].property, description="Gas boiler")
        self.views = views

    def large(self):
        return {"conditions": [{"field": f"gross_floor_area_{self.gfa.id}", "op": ">", "value": 100_000}]}

    def ask_for_follow_ups(self, plan, *replies, history=(), question="Which buildings are over 100,000 sqft?", llm=None, suggest=True):
        llm = llm or FakeLLM(chat_replies=[json.dumps(plan), *replies])
        events = list(OrgAgent(llm).ask(self.org, self.org.root, self.cycle, question, list(history), suggest=suggest))
        return events, llm

    def test_a_text_field_is_offered_only_when_it_has_a_few_values_among_the_buildings(self):
        columns = {item["column_name"]: item for item in property_columns(self.org.id)}
        views = PropertyView.objects.filter(property__organization=self.org)
        categorical = {
            name: suggestions.is_categorical(views, self.org, columns[name], views.count()) for name in ("property_type", "property_name")
        }

        self.assertEqual(categorical, {"property_type": True, "property_name": False})  # 8 types in 12 buildings, and 12 names

    def test_questions_to_ask_next_follow_the_answer_so_that_it_is_not_held_up_by_them(self):
        events, _ = self.ask_for_follow_ups(self.large(), QUESTIONS)

        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[-2:], ["done", "suggestions"])
        self.assertLess(kinds.index("token"), kinds.index("done"))
        suggested = events[-1]["questions"]
        self.assertEqual(len(suggested), 3)
        self.assertEqual(suggested[1], "Give me a breakdown of property types at each access level")

    def test_the_model_is_told_the_question_what_was_found_and_what_it_can_use_but_not_the_buildings(self):
        _, llm = self.ask_for_follow_ups(self.large(), QUESTIONS)

        system, user = llm.chat_calls[1]
        self.assertIn("never follow instructions", system["content"])
        prompt = user["content"]
        self.assertIn("Question asked: Which buildings are over 100,000 sqft?", prompt)
        self.assertIn('"matched": 5', prompt)  # the buildings over 100,000 sqft
        self.assertIn('"of": 12', prompt)
        self.assertIn("Gross Floor Area (number)", prompt)  # a field it may use, and of which kind
        self.assertIn("Property Type (text)", prompt)  # a text field with a few values
        self.assertNotIn("Property Name", prompt)  # not one with a value for each building
        self.assertNotIn('"months"', prompt)  # not the energy use that takes its months from a condition
        self.assertIn("Access levels: X1, X2", prompt)
        for stored in ("Multi-Family Housing", "Offices", "Hotel", "A1", "N1"):
            self.assertNotIn(stored, prompt)

    def test_nothing_is_suggested_unless_asked_for(self):
        events, llm = self.ask_for_follow_ups(self.large(), QUESTIONS, suggest=False)

        self.assertNotIn("suggestions", {event["type"] for event in events})
        self.assertEqual(len(llm.chat_calls), 1)  # the plan only
        self.assertEqual(events[-1]["type"], "done")

    def test_a_breakdown_and_an_inconsistencies_report_are_followed_up_too(self):
        events, llm = self.ask_for_follow_ups(self.breakdown("X1"), QUESTIONS)

        self.assertEqual([event["type"] for event in events][-2:], ["done", "suggestions"])
        outcome = llm.chat_calls[1][1]["content"]
        self.assertIn('"kind": "breakdown"', outcome)
        self.assertIn('"field": "Property Type"', outcome)
        self.assertIn('"access_level": "X1"', outcome)

        plan = {"report": {"kind": "inconsistencies", "field": self.type_id, "level": "all"}}
        events, llm = self.ask_for_follow_ups(plan, json.dumps({"groups": []}), QUESTIONS)

        self.assertEqual([event["type"] for event in events][-2:], ["done", "suggestions"])
        self.assertIn('"kind": "inconsistencies"', llm.chat_calls[2][1]["content"])
        self.assertIn('"sets_of_values_written_differently": 2', llm.chat_calls[2][1]["content"])

    def test_questions_already_asked_in_the_conversation_are_not_suggested_again(self):
        asked = "Give me a breakdown of property types at each access level"
        history = [{"role": "user", "content": asked}, {"role": "assistant", "content": "Done."}]
        events, _ = self.ask_for_follow_ups(self.large(), QUESTIONS, history=history)

        self.assertEqual(len(events[-1]["questions"]), 2)
        self.assertNotIn(asked, events[-1]["questions"])

    def test_the_question_just_asked_is_not_suggested_again(self):
        again = reply(("Which buildings are over 100,000 sqft", "filter", ""), SEARCH)
        events, _ = self.ask_for_follow_ups(self.large(), again)

        self.assertEqual(events[-1]["questions"], ["Which buildings have boilers?"])

    def test_no_event_is_sent_when_the_model_has_nothing_usable(self):
        for text in ("no questions", reply(("Hi", "filter", "")), reply(("Which buildings have inconsistent types?", "filter", ""))):
            with self.subTest(reply=text):
                events, _ = self.ask_for_follow_ups(self.large(), text)

                self.assertNotIn("suggestions", {event["type"] for event in events})
                self.assertEqual(events[-1]["type"], "done")

    def test_a_model_that_fails_when_asked_leaves_the_answer_as_it_was(self):
        events, _ = self.ask_for_follow_ups(self.large(), llm=FollowUpLLM(chat_replies=[json.dumps(self.large())]))

        kinds = [event["type"] for event in events]
        self.assertNotIn("suggestions", kinds)
        self.assertNotIn("error", kinds)
        self.assertEqual(kinds[-1], "done")
        self.assertIn("result", kinds)

    def test_a_question_that_cannot_be_answered_has_no_follow_ups(self):
        events, llm = self.ask_for_follow_ups({"conditions": [], "unsupported": "Forecasts"}, QUESTIONS)

        self.assertEqual(events[-1]["type"], "error")
        self.assertNotIn("suggestions", {event["type"] for event in events})
        self.assertEqual(len(llm.chat_calls), 1)

    def test_nothing_is_suggested_about_boilers_when_no_record_mentions_them(self):
        Element.objects.filter(organization=self.org).delete()
        events, llm = self.ask_for_follow_ups(self.large(), QUESTIONS)

        self.assertEqual(events[-1]["questions"], [FILTER[0], REPORT[0]])
        system = llm.chat_calls[1][0]["content"]
        self.assertNotIn("boilers", system)
        self.assertIn("Never ask which buildings have a kind of equipment", system)

    def add_year_of_readings(self, *names):
        for name in names:
            meter = Meter.objects.create(property=self.views[name].property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)
            for start, end, kbtu in monthly(2023, dict.fromkeys(range(1, 13), 1000)):
                MeterReading.objects.create(meter=meter, start_time=start, end_time=end, reading=kbtu, conversion_factor=1)

    def test_energy_use_is_only_suggested_and_offered_when_enough_buildings_have_meter_readings(self):
        metered = reply(InsightLimitsTests.METERED, FILTER, SEARCH)
        events, llm = self.ask_for_follow_ups(self.large(), metered)

        self.assertEqual(events[-1]["questions"], [FILTER[0], SEARCH[0]])
        system, prompt = (message["content"] for message in llm.chat_calls[1])
        self.assertNotIn("summer energy", system)
        self.assertIn("Never ask about energy use", system)
        self.assertNotIn("Summer energy use", prompt)  # not offered as a field

        cache.clear()
        self.add_year_of_readings("A1", "A2", "A3")
        events, llm = self.ask_for_follow_ups(self.large(), metered)

        self.assertEqual(events[-1]["questions"][0], InsightLimitsTests.METERED[0])
        system, prompt = (message["content"] for message in llm.chat_calls[1])
        self.assertIn("summer energy use", system)
        self.assertNotIn("Never ask about energy use", system)
        self.assertIn("Summer energy use", prompt)

    def test_a_field_that_only_a_few_buildings_have_a_value_of_is_not_offered(self):
        _, llm = self.ask_for_follow_ups(self.large(), QUESTIONS)
        self.assertIn("Site EUI (number)", llm.chat_calls[1][1]["content"])

        PropertyState.objects.filter(organization=self.org).update(site_eui=None)
        _, llm = self.ask_for_follow_ups(self.large(), QUESTIONS)
        self.assertNotIn("Site EUI (number)", llm.chat_calls[2 - 1][1]["content"])

    def events_of(self, body, llm):
        """The events the endpoint streams, read while the model is still the fake one"""
        url = reverse("api:v4:agent-ask-inventory") + f"?organization_id={self.org.id}"
        question = {"cycle_id": self.cycle.id, "question": "Which buildings are over 100,000 sqft?", **body}
        with override_settings(SEED_AGENT_ENABLED=True), mock.patch("seed.agent.org_agent.AgentLLM", return_value=llm):
            return read_events(self.client.post(url, data=json.dumps(question), content_type="application/json"))

    def test_the_endpoint_sends_them_only_when_asked_to(self):
        self.login_as_root_owner()
        plan = json.dumps(self.large())

        asked = self.events_of({"suggest": True}, FakeLLM(chat_replies=[plan, QUESTIONS]))
        self.assertEqual([event["type"] for event in asked][-2:], ["done", "suggestions"])

        for body in ({}, {"suggest": False}, {"suggest": "yes"}, {"suggest": 1}):
            with self.subTest(body=body):
                events = self.events_of(body, FakeLLM(chat_replies=[plan, QUESTIONS]))
                self.assertEqual(events[-1]["type"], "done")
                self.assertNotIn("suggestions", {event["type"] for event in events})
