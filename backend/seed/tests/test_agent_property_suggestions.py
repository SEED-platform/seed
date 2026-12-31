"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Follow-up questions offered after an answer about one property
"""

import json
from dataclasses import replace
from datetime import date
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from seed.agent import property_suggestions
from seed.agent.documents import index_document
from seed.agent.llm import AgentLLMError
from seed.agent.property_agent import PropertyAgent, property_insight
from seed.agent.property_suggestions import PropertyInsight
from seed.models import Cycle, InventoryDocument, PropertyState, PropertyView, User
from seed.test_helpers.fake import FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.utils.organizations import create_organization

EVERYTHING = PropertyInsight(documents=("audit.pdf",), fields=(("Site EUI", True), ("Property Type", False)), cycles=3, benchmark=True)
RECORD_ONLY = PropertyInsight(documents=(), fields=(("Property Type", False),), cycles=1, benchmark=False)

DOCUMENTS = "What does the audit recommend for the lighting?"
RECORD = "What is the gross floor area of this building?"
CHART = "Plot the site EUI over the cycles"
BENCHMARK = "How does this building compare with similar buildings?"


def reply(*lines):
    return "\n".join(f"{kind} | {question}" for kind, question in lines)


class ParseQuestionsTests(SimpleTestCase):
    def parse(self, *lines, asked=(), insight=EVERYTHING):
        return property_suggestions.parse_questions(reply(*lines), asked, insight)

    def test_the_questions_of_a_reply_are_kept_in_order(self):
        self.assertEqual(self.parse(("documents", DOCUMENTS), ("chart", CHART), ("benchmark", BENCHMARK)), [DOCUMENTS, CHART, BENCHMARK])

    def test_at_most_three_are_kept(self):
        self.assertEqual(len(self.parse(("documents", DOCUMENTS), ("record", RECORD), ("chart", CHART), ("benchmark", BENCHMARK))), 3)

    def test_lines_not_in_the_form_are_left_out(self):
        self.assertEqual(
            property_suggestions.parse_questions(f"Sure:\n- record | {RECORD}\nfilter | {DOCUMENTS}\n{CHART}", [], EVERYTHING), [RECORD]
        )

    def test_questions_already_asked_or_repeated_are_left_out(self):
        self.assertEqual(self.parse(("record", RECORD), ("record", RECORD.upper()), asked=[DOCUMENTS + " "]), [RECORD])
        self.assertEqual(self.parse(("documents", DOCUMENTS), asked=[DOCUMENTS.lower().rstrip("?")]), [])

    def test_a_question_must_be_answered_as_its_kind_says(self):
        # a chart that does not say to plot would be answered from the sources, and a question that says to plot would be charted
        self.assertEqual(self.parse(("chart", "What was the site EUI in each cycle?")), [])
        self.assertEqual(self.parse(("record", CHART)), [])
        self.assertEqual(self.parse(("documents", BENCHMARK)), [])
        self.assertEqual(self.parse(("benchmark", "What is the site EUI?")), [])

    def test_nothing_is_offered_that_the_property_has_no_data_for(self):
        self.assertEqual(self.parse(("documents", DOCUMENTS), ("chart", CHART), ("benchmark", BENCHMARK), insight=RECORD_ONLY), [])
        self.assertEqual(self.parse(("record", RECORD), insight=RECORD_ONLY), [RECORD])

    def test_the_prompt_lists_only_the_kinds_the_property_has_data_for(self):
        prompt = property_suggestions.system_prompt(RECORD_ONLY)
        self.assertIn("- record:", prompt)
        for kind in ("documents", "chart", "benchmark"):
            self.assertNotIn(f"- {kind}:", prompt)
        self.assertIn("never ask what a document,", prompt)
        prompt = property_suggestions.system_prompt(EVERYTHING)
        self.assertNotIn("never ask what a document,", prompt)
        for kind in ("documents", "record", "chart", "benchmark"):
            self.assertIn(f"- {kind}:", prompt)

    def test_a_chart_needs_more_than_one_cycle_and_a_number(self):
        self.assertNotIn("chart", PropertyInsight((), (("Site EUI", True),), 1, False).kinds)
        self.assertNotIn("chart", PropertyInsight((), (("Property Type", False),), 2, False).kinds)
        self.assertIn("chart", PropertyInsight((), (("Site EUI", True),), 2, False).kinds)

    def test_a_question_about_measures_is_offered_only_after_measures_were_recommended(self):
        reply = "measures | What would an LED retrofit save in this building?\nrecord | What is the property type?"
        self.assertEqual(property_suggestions.parse_questions(reply, [], RECORD_ONLY), ["What is the property type?"])
        self.assertNotIn("- measures:", property_suggestions.system_prompt(RECORD_ONLY))
        after_advice = replace(RECORD_ONLY, measures=True)
        self.assertIn("- measures:", property_suggestions.system_prompt(after_advice))
        self.assertEqual(
            property_suggestions.parse_questions(reply, [], after_advice),
            ["What would an LED retrofit save in this building?", "What is the property type?"],
        )

    def test_a_model_that_fails_suggests_nothing(self):
        llm = FakeLLM()
        llm.chat = mock.Mock(side_effect=AgentLLMError("down"))
        self.assertEqual(property_suggestions.follow_ups(llm, question="q?", answer="a", asked=[], insight=EVERYTHING), [])

    def test_the_prompt_masks_credentials(self):
        llm = FakeLLM(chat_replies=[reply(("record", RECORD))])
        questions = property_suggestions.follow_ups(
            llm, question="login?", answer="The password = Sup3rS3cretValue", asked=[], insight=RECORD_ONLY
        )
        self.assertEqual(questions, [RECORD])
        self.assertNotIn("Sup3rS3cretValue", json.dumps(llm.chat_calls))


@override_settings(SEED_AGENT_ENABLED=True)
class PropertyAgentSuggestionTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("agent_suggest@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "agent-suggest-org")
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view()
        PropertyState.objects.filter(pk=self.view.state_id).update(site_eui=120, property_type="Office")
        self.view = PropertyView.objects.get(pk=self.view.pk)

    def test_the_insight_says_what_the_property_has(self):
        insight = property_insight(self.view)
        self.assertEqual((insight.documents, insight.cycles, insight.benchmark), ((), 1, True))
        self.assertIn(("Site EUI", True), insight.fields)

        document = InventoryDocument.objects.create(
            property=self.view.property, filename="audit.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("a.idf", b"boiler")
        )
        index_document(document, FakeLLM())
        InventoryDocument.objects.create(
            property=self.view.property, filename="unread.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("u.idf", b"x")
        )
        PropertyState.objects.filter(pk=self.view.state_id).update(property_type="Not a type anyone has")
        insight = property_insight(PropertyView.objects.get(pk=self.view.pk))
        self.assertEqual((insight.documents, insight.benchmark), (("audit.idf",), False))

    def test_suggestions_follow_the_done_event_when_asked_for(self):
        llm = FakeLLM(chat_replies=['{"question": "boiler?", "queries": ["boiler"]}', reply(("record", RECORD), ("chart", CHART))])
        events = list(PropertyAgent(llm).ask(self.view, "boiler?", [], suggest=True))
        self.assertEqual([event["type"] for event in events[-2:]], ["done", "suggestions"])
        # one cycle: nothing to chart
        self.assertEqual(events[-1]["questions"], [RECORD])
        prompt = llm.chat_calls[-1][-1]["content"]
        self.assertIn("Answer: An answer [1].", prompt)

    def test_no_suggestions_without_asking_or_after_an_error(self):
        llm = FakeLLM(chat_replies=['{"question": "boiler?", "queries": ["boiler"]}'])
        events = list(PropertyAgent(llm).ask(self.view, "boiler?", []))
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(len(llm.chat_calls), 1)

        llm = FakeLLM(stream_error=AgentLLMError("down"))
        events = list(PropertyAgent(llm).ask(self.view, "boiler?", [], suggest=True))
        self.assertEqual(events[-1]["type"], "error")

    def test_a_benchmark_answer_is_followed_by_suggestions_too(self):
        llm = FakeLLM(chat_replies=[reply(("record", RECORD))])
        events = list(PropertyAgent(llm).ask(self.view, BENCHMARK, [], suggest=True))
        self.assertEqual(events[-1], {"type": "suggestions", "questions": [RECORD]})


@override_settings(SEED_AGENT_ENABLED=True)
class AskPropertySuggestionViewTests(TestCase):
    def setUp(self):
        user = User.objects.create_superuser("agent_suggest_view@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "agent-suggest-view-org")
        self.client.force_login(user)
        cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view(cycle=cycle)

    def ask(self, body, replies):
        llm = FakeLLM(chat_replies=replies)
        url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": self.view.id}) + f"?organization_id={self.org.id}"
        with mock.patch("seed.agent.property_agent.AgentLLM", return_value=llm):
            response = self.client.post(url, data=json.dumps(body), content_type="application/json")
            # the answer streams as it is read, so it is read while the model is the fake one
            return read_events(response)

    def test_the_property_endpoint_suggests_by_default(self):
        events = self.ask({"question": "boiler?"}, ['{"question": "boiler?", "queries": ["boiler"]}', reply(("record", RECORD))])
        self.assertEqual(events[-1], {"type": "suggestions", "questions": [RECORD]})

    def test_suggest_false_turns_them_off(self):
        events = self.ask(
            {"question": "boiler?", "suggest": False}, ['{"question": "boiler?", "queries": ["boiler"]}', reply(("record", RECORD))]
        )
        self.assertEqual(events[-1]["type"], "done")
