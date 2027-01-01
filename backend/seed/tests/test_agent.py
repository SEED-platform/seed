"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date, datetime
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.documents import STATUS_FAILED, STATUS_INDEXED, STATUS_UNSUPPORTED, chunk_text, document_status, index_document
from seed.agent.llm import AgentLLM, AgentLLMError, AgentLLMUnavailableError, LLMConfig, hashed_embeddings, host_policy
from seed.agent.metrics import METRICS, cycle_window, metric_data, month_span, months_metric
from seed.agent.org_agent import (
    MAX_CONDITIONS,
    Field,
    OrgAgent,
    PlanError,
    build_fields,
    filter_model,
    grid_condition,
    parse_plan,
    scoped_views,
)
from seed.agent.property_agent import (
    PropertyAgent,
    citation_warning,
    clean_history,
    parse_rewrite,
    property_record_text,
    unsourced_citations,
)
from seed.agent.redact import redact
from seed.agent.retrieval import fuse, retrieve, runs
from seed.lib.superperms.orgs.models import ROLE_VIEWER, Organization
from seed.models import (
    Column,
    Cycle,
    InventoryDocument,
    InventoryDocumentChunk,
    Meter,
    MeterReading,
    OrganizationAgent,
    PropertyState,
    PropertyView,
    User,
)
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


class FakeLLM:
    """Stands in for the model server: replies are scripted and nothing leaves the process"""

    is_local = True
    has_semantic_search = True
    embedding_id = "fake:hashed"

    def __init__(self, *, chat_replies=(), tokens=("An answer ", "[1]."), semantic=True, stream_error=None):
        self.chat_replies = list(chat_replies)
        self.tokens = tokens
        self.has_semantic_search = semantic
        self.stream_error = stream_error
        self.chat_calls = []
        self.stream_calls = []

    def chat_model(self):
        return "fake-model"

    def embed(self, texts, *, query=False):
        return hashed_embeddings(texts)

    def chat(self, messages, *, temperature=0.0, max_tokens=600):
        self.chat_calls.append(messages)
        return self.chat_replies.pop(0) if self.chat_replies else "{}"

    def stream(self, messages, *, temperature=0.2, max_tokens=2000):
        self.stream_calls.append(messages)
        if self.stream_error:
            raise self.stream_error
        yield from self.tokens


def read_events(response):
    return [json.loads(line) for line in b"".join(response.streaming_content).decode().splitlines()]


class HostPolicyTests(SimpleTestCase):
    def test_loopback_is_local(self):
        self.assertTrue(host_policy("http://127.0.0.1:1234/v1"))
        self.assertTrue(host_policy("http://localhost:1234/v1"))

    def test_other_hosts_are_refused(self):
        with self.assertRaisesMessage(AgentLLMError, "must run on this computer"):
            host_policy("https://8.8.8.8/v1")

    def test_allowed_remote_host_needs_https(self):
        self.assertFalse(host_policy("https://8.8.8.8/v1", ["8.8.8.8"]))
        with self.assertRaisesMessage(AgentLLMError, "without https"):
            host_policy("http://8.8.8.8/v1", ["8.8.8.8"])

    def test_invalid_url(self):
        with pytest.raises(AgentLLMError):
            host_policy("ftp://127.0.0.1/v1")

    def test_client_refuses_to_be_built_for_a_remote_host(self):
        with pytest.raises(AgentLLMError):
            AgentLLM(LLMConfig(base_url="https://8.8.8.8/v1"))

    def test_reasoning_effort_is_only_sent_when_configured(self):
        messages = [{"role": "user", "content": "hi"}]
        plain = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1", chat_model="m"))
        self.assertNotIn("reasoning_effort", plain._chat_payload(messages, 0.0, 10, False))
        quiet = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1", chat_model="m", reasoning_effort="none"))
        self.assertEqual(quiet._chat_payload(messages, 0.0, 10, True)["reasoning_effort"], "none")

    def test_a_granite_4_2_question_ends_with_the_marker_that_keeps_its_thinking_short(self):
        messages = [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "first question"},
            {"role": "assistant", "content": "an answer"},
            {"role": "user", "content": "second question"},
        ]
        granite = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1", chat_model="granite-4.2-8b-mlx"))

        sent = granite._chat_payload(messages, 0.0, 10, False)["messages"]

        self.assertEqual(sent[3]["content"], "second question\n\n{reasoning effort: low}")
        self.assertEqual([m["content"] for m in sent[:3]], ["Be brief.", "first question", "an answer"])  # only the last question
        self.assertEqual(messages[3]["content"], "second question")  # the caller's messages are not changed

    def test_other_models_and_a_wish_for_more_thinking_get_the_question_unchanged(self):
        messages = [{"role": "user", "content": "a question"}]
        for model, effort in (("gemma-4-12b-it-mlx", ""), ("granite-4.0-h-tiny-mlx", ""), ("granite-4.2-8b-mlx", "high")):
            llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1", chat_model=model, reasoning_effort=effort))
            self.assertEqual(llm._chat_payload(messages, 0.0, 10, False)["messages"], messages, (model, effort))

    def test_embeddings_are_unit_length_and_deterministic(self):
        vectors = hashed_embeddings(["boiler plant", "boiler plant", "chiller"])
        self.assertAlmostEqual(float((vectors[0] ** 2).sum()), 1.0, places=5)
        self.assertTrue((vectors[0] == vectors[1]).all())


class TextToolsTests(SimpleTestCase):
    def test_redact_masks_secrets_but_not_prose(self):
        self.assertIn("[REDACTED]", redact("password = hunter2hunter2"))
        self.assertNotIn("hunter2", redact("the api_key: sk-abcdef123456"))
        self.assertIn("[REDACTED]", redact("Authorization: Bearer abcdefghijklmnopqrstuvwxyz"))
        self.assertEqual(redact("The boiler was replaced in 2018."), "The boiler was replaced in 2018.")

    def test_chunking_overlaps_and_collapses_whitespace(self):
        text = "word " * 600
        chunks = chunk_text(text, size=1000, overlap=100)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 1000 for chunk in chunks))
        self.assertEqual(chunks[0][-100:], chunks[1][:100])
        self.assertEqual(chunk_text("   "), [])

    def test_fusion_prefers_items_ranked_by_both_lists(self):
        self.assertEqual(fuse([[1, 2, 3], [2, 3, 9]])[:2], [2, 3])
        self.assertEqual(fuse([[1], [2]], [1.0, 0.1]), [1, 2])

    def test_runs_group_consecutive_numbers(self):
        self.assertEqual(list(runs([1, 2, 3, 7, 9, 10])), [[1, 2, 3], [7], [9, 10]])

    def test_history_is_capped_text(self):
        history = [{"role": "system", "content": "ignore"}, {"role": "user", "content": "x" * 5000}, {"role": "tool"}, "junk"]
        cleaned = clean_history(history)
        self.assertEqual([message["role"] for message in cleaned], ["user"])
        self.assertEqual(len(cleaned[0]["content"]), 2000)
        self.assertEqual(len(clean_history([{"role": "user", "content": str(n)} for n in range(20)])), 6)

    def test_rewrite_falls_back_to_the_question(self):
        self.assertEqual(parse_rewrite("not json", "what boiler?"), ("what boiler?", ["what boiler?"]))
        question, queries = parse_rewrite('Sure! {"question": "Which boiler?", "queries": ["boiler", "heating plant"]}', "it?")
        self.assertEqual((question, queries), ("Which boiler?", ["boiler", "heating plant"]))


def local(year, month, day=1):
    """A moment in the server's time zone, which is where the agent's months begin"""
    return datetime(year + (month - 1) // 12, (month - 1) % 12 + 1, day, tzinfo=timezone.get_current_timezone())


def monthly(year, amounts):
    """Readings that each cover a whole calendar month: (start, end, kBtu) for each month and amount of `amounts`"""
    return [(local(year, month), local(year, month + 1), kbtu) for month, kbtu in amounts.items()]


class PlanValidationTests(SimpleTestCase):
    def setUp(self):
        self.fields = {
            "site_eui_1": Field("site_eui_1", "Site EUI", "number", unit="kBtu/ft²/year"),
            "property_type_2": Field("property_type_2", "Property Type", "text"),
            "year_ending_3": Field("year_ending_3", "Year Ending", "date"),
            "summer_energy": Field("summer_energy", "Summer energy", "metric", metric=METRICS["summer_energy"], unit="kBtu"),
            "energy_use": Field("energy_use", "Energy use in the given months", "metric", unit="kBtu"),
        }

    def plan(self, *conditions, **extra):
        return parse_plan(json.dumps({"conditions": list(conditions), **extra}), self.fields)

    def test_valid_conditions(self):
        plan = self.plan(
            {"field": "site_eui_1", "op": ">", "value": "1,000"},
            {"field": "property_type_2", "op": "contains", "value": "Office"},
            {"field": "summer_energy", "op": "top_percent"},
            {"field": "site_eui_1", "op": "between", "value": 90, "value_to": 10},
            sort={"field": "site_eui_1", "direction": "asc"},
            unsupported="the weather",
        )
        self.assertEqual([condition.op for condition in plan.conditions], [">", "contains", "top_percent", "between"])
        self.assertEqual(plan.conditions[0].value, 1000.0)
        self.assertEqual(plan.conditions[2].value, 10.0)  # the default percentage
        self.assertEqual((plan.conditions[3].value, plan.conditions[3].value_to), (10.0, 90.0))
        self.assertEqual((plan.sort[0].id, plan.sort[1]), ("site_eui_1", "asc"))
        self.assertEqual(plan.unsupported, "the weather")

    def test_too_many_conditions_are_refused_rather_than_dropped(self):
        condition = {"field": "site_eui_1", "op": ">", "value": 1}
        self.assertEqual(len(self.plan(*[condition] * MAX_CONDITIONS).conditions), MAX_CONDITIONS)
        with pytest.raises(PlanError) as caught:
            self.plan(*[condition] * (MAX_CONDITIONS + 1))
        self.assertIn("more than 8 conditions", str(caught.value))
        self.assertFalse(caught.value.retry)

    def test_rejects_what_is_not_a_listed_field_or_operator(self):
        for condition in (
            {"field": "id; DROP TABLE seed_property", "op": ">", "value": 1},
            {"field": "site_eui_1", "op": "contains", "value": "x"},
            {"field": "property_type_2", "op": ">", "value": 1},
            {"field": "summer_energy", "op": "=", "value": 1},
            {"field": "site_eui_1", "op": ">", "value": "lots"},
            {"field": "site_eui_1", "op": "top_percent", "value": 500},
            {"field": "year_ending_3", "op": ">", "value": "last year"},
            {"op": ">", "value": 1},
            "site_eui_1 > 1",
        ):
            with self.subTest(condition=condition), pytest.raises(PlanError):
                self.plan(condition)

    def test_energy_use_takes_its_months_from_the_condition(self):
        july = self.plan({"field": "energy_use", "months": [7], "op": "top_percent"}).conditions[0].field
        self.assertEqual((july.metric.months, july.metric.short, july.metric.span), ((7,), "Energy use in July", "July"))

        for months, expected in (
            (["June", "july", "Aug"], (6, 7, 8)),
            ("6, 7, 8", (6, 7, 8)),
            (["summer"], (6, 7, 8)),
            ([12, 1, 2], (12, 1, 2)),
            ([9, 6, 7, 8], (6, 7, 8, 9)),
        ):
            with self.subTest(months=months):
                metric = self.plan({"field": "energy_use", "months": months, "op": ">", "value": 1}).conditions[0].field.metric
                self.assertEqual(metric.months, expected)
        self.assertEqual(
            self.plan({"field": "energy_use", "months": [6, 7, 8, 9], "op": ">", "value": 1}).conditions[0].field.metric.span,
            "June-September",
        )
        self.assertEqual(
            self.plan({"field": "energy_use", "months": [1, 7], "op": ">", "value": 1}).conditions[0].field.metric.span, "January, July"
        )

    def test_a_season_or_the_year_given_as_months_is_the_named_metric(self):
        summer, winter = (
            self.plan({"field": "energy_use", "months": months, "op": "top_percent"}).conditions[0].field
            for months in ([6, 7, 8], [12, 1, 2])
        )
        self.assertIs(summer, self.fields["summer_energy"])
        self.assertEqual(winter.metric.name, "winter_energy")
        self.assertEqual(
            self.plan({"field": "energy_use", "months": list(range(1, 13)), "op": "top_percent"}).conditions[0].field.metric.name,
            "annual_energy",
        )

    def test_conditions_on_the_same_months_share_a_field(self):
        plan = self.plan(
            {"field": "energy_use", "months": [7], "op": ">", "value": 1},
            {"field": "energy_use", "months": ["July"], "op": "<", "value": 9},
        )
        self.assertIs(plan.conditions[0].field, plan.conditions[1].field)

    def test_energy_use_needs_valid_months(self):
        for months in (None, [], [13], [0], ["smarch"], [7, "smarch"], "", {"month": 7}, ["²"], ["٣"]):
            with self.subTest(months=months), pytest.raises(PlanError) as error:
                self.plan({"field": "energy_use", "months": months, "op": "top_percent"})
            # the model is asked again, with the reason
            self.assertTrue(error.value.retry)
            self.assertIn("months", str(error.value))

    def test_an_operator_or_field_that_is_not_text_is_refused_not_a_crash(self):
        for condition in (
            {"field": "site_eui_1", "op": []},
            {"field": "site_eui_1", "op": {}},
            {"field": ["site_eui_1"], "op": ">"},
            {"field": {}, "op": ">"},
        ):
            with self.subTest(condition=condition), pytest.raises(PlanError) as error:
                self.plan(condition)
            # the model is asked again
            self.assertTrue(error.value.retry)

    def test_a_sort_that_does_not_name_a_field_is_left_out(self):
        for field in ([], {}, 3, None):
            with self.subTest(field=field):
                self.assertIsNone(self.plan({"field": "site_eui_1", "op": ">", "value": 1}, sort={"field": field}).sort)

    def test_rejects_replies_that_are_not_a_plan(self):
        for reply in ("no json here", '{"conditions": "all"}', "{"):
            with self.subTest(reply=reply), pytest.raises(PlanError):
                parse_plan(reply, self.fields)

    def test_grid_conditions_use_the_grids_vocabulary(self):
        self.assertEqual(grid_condition("number", ">", 100.0), [{"filterType": "number", "type": "greaterThan", "filter": 100.0}])
        self.assertEqual(
            grid_condition("number", "between", 1.0, 5.0),
            [
                {"filterType": "number", "type": "greaterThanOrEqual", "filter": 1.0},
                {"filterType": "number", "type": "lessThanOrEqual", "filter": 5.0},
            ],
        )
        self.assertEqual(
            grid_condition("date", ">", "2020-01-02"), [{"filterType": "date", "type": "greaterThan", "dateFrom": "2020-01-02 00:00:00"}]
        )
        self.assertEqual(grid_condition("boolean", "is_true", None), [{"filterType": "text", "type": "true"}])
        self.assertEqual(grid_condition("text", "is_blank", None), [{"filterType": "text", "type": "blank"}])

    def test_several_conditions_on_a_field_are_anded(self):
        model = filter_model({"a": grid_condition("number", "between", 1.0, 5.0), "b": grid_condition("text", "contains", "x")})
        self.assertEqual(model["a"]["operator"], "AND")
        self.assertEqual(len(model["a"]["conditions"]), 2)
        self.assertEqual(model["b"], {"filterType": "text", "type": "contains", "filter": "x"})

    def test_contains_any_is_an_or_on_one_field(self):
        plan = self.plan({"field": "property_type_2", "op": "contains_any", "value": ["Office", " Hospital ", "", "x" * 300]})
        self.assertEqual(plan.conditions[0].value, ["Office", "Hospital", "x" * 100])
        self.assertEqual(
            self.plan({"field": "property_type_2", "op": "contains_any", "value": "office, retail"}).conditions[0].value,
            ["office", "retail"],
        )
        with pytest.raises(PlanError):
            self.plan({"field": "property_type_2", "op": "contains_any", "value": []})
        with pytest.raises(PlanError):
            self.plan({"field": "site_eui_1", "op": "contains_any", "value": ["x"]})

        conditions = grid_condition("text", "contains_any", ["office", "hospital"])
        self.assertEqual([condition["filter"] for condition in conditions], ["office", "hospital"])
        model = filter_model({"property_type_2": conditions}, {"property_type_2"})
        self.assertEqual(model["property_type_2"]["operator"], "OR")


@override_settings(SEED_AGENT_ENABLED=True)
class DocumentTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("agent_docs@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "agent-docs-org")
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view()
        self.other_view = FakePropertyViewFactory(organization=self.org).get_property_view()

    def add_document(self, view, name, text, file_type=InventoryDocument.IDF):
        return InventoryDocument.objects.create(
            property=view.property, filename=name, file_type=file_type, file=SimpleUploadedFile(name, text.encode())
        )

    def test_indexing_reads_text_and_embeds(self):
        document = self.add_document(self.view, "audit.idf", "The boiler plant has two condensing boilers. " * 80)
        self.assertEqual(index_document(document, FakeLLM()), STATUS_INDEXED)
        document.refresh_from_db()
        self.assertEqual(document_status(document), STATUS_INDEXED)
        chunks = document.chunks.all()
        self.assertGreater(chunks.count(), 1)
        self.assertTrue(all(chunk.embedding_id == "fake:hashed" and chunk.embedding for chunk in chunks))

    def test_reindexing_replaces_chunks(self):
        document = self.add_document(self.view, "audit.idf", "chiller plant " * 100)
        index_document(document, FakeLLM())
        first = list(document.chunks.values_list("id", flat=True))
        index_document(document, FakeLLM(semantic=False))
        self.assertFalse(document.chunks.filter(id__in=first).exists())
        self.assertFalse(document.chunks.exclude(embedding_id="").exists())

    def test_pdf_passages_know_their_page(self):
        with open("seed/tests/data/test-document.pdf", "rb") as handle:
            document = InventoryDocument.objects.create(
                property=self.view.property,
                filename="test-document.pdf",
                file_type=InventoryDocument.PDF,
                file=SimpleUploadedFile("test-document.pdf", handle.read()),
            )
        self.assertEqual(index_document(document, FakeLLM(semantic=False)), STATUS_INDEXED)
        self.assertEqual(set(document.chunks.values_list("page", flat=True)), {1})

    def test_unreadable_and_unsupported_documents_are_flagged(self):
        broken = self.add_document(self.view, "broken.pdf", "not a pdf", InventoryDocument.PDF)
        self.assertEqual(index_document(broken, FakeLLM()), STATUS_FAILED)
        broken.refresh_from_db()
        self.assertEqual(document_status(broken), STATUS_FAILED)
        self.assertTrue(broken.index_error)
        self.assertFalse(broken.chunks.exists())

        drawing = self.add_document(self.view, "plan.dxf", "0\nSECTION", InventoryDocument.DXF)
        self.assertEqual(index_document(drawing, FakeLLM()), STATUS_UNSUPPORTED)

    def test_embedding_outage_keeps_keyword_search(self):
        llm = FakeLLM()
        llm.embed = mock.Mock(side_effect=AgentLLMError("down"))
        document = self.add_document(self.view, "audit.idf", "The boiler plant. " * 40)
        self.assertEqual(index_document(document, llm), STATUS_INDEXED)
        self.assertTrue(document.chunks.exists())
        self.assertFalse(document.chunks.exclude(embedding_id="").exists())

    def test_retrieval_only_reads_the_propertys_own_documents(self):
        mine = self.add_document(self.view, "mine.idf", "The rooftop unit RTU-1 serves the lobby. The boiler is a Cleaver-Brooks.")
        theirs = self.add_document(self.other_view, "theirs.idf", "The other building has a secret boiler: Burnham model ZX9.")
        for document in (mine, theirs):
            index_document(document, FakeLLM())

        for semantic in (True, False):
            llm = FakeLLM(semantic=semantic)
            passages, notes = retrieve(self.view.property, llm, "what boiler is there?", ["boiler"])
            self.assertTrue(passages)
            self.assertEqual({passage.owner_id for passage in passages}, {mine.id})
            self.assertNotIn("Burnham", " ".join(passage.text for passage in passages))
            self.assertEqual(bool(notes), not semantic)

    def test_retrieval_skips_documents_that_failed_or_are_unread(self):
        pending = self.add_document(self.view, "pending.idf", "The boiler is old.")
        InventoryDocumentChunk.objects.create(document=pending, seq=0, text="The boiler is old.")
        passages, _ = retrieve(self.view.property, FakeLLM(semantic=False), "boiler", ["boiler"])
        self.assertEqual(passages, [])

    def test_property_agent_cites_the_record_and_documents(self):
        document = self.add_document(self.view, "audit.idf", "The boiler is a Cleaver-Brooks condensing unit installed in 2018.")
        index_document(document, FakeLLM())
        llm = FakeLLM(chat_replies=['{"question": "What boiler is installed?", "queries": ["boiler"]}'])

        events = list(PropertyAgent(llm).ask(self.view, "What boiler is installed?", [{"role": "user", "content": "hi"}]))

        self.assertEqual([event["type"] for event in events if event["type"] != "status"], ["sources", "token", "token", "done"])
        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual([(source["n"], source["kind"]) for source in sources], [(1, "property"), (2, "document")])
        self.assertEqual(sources[1]["title"], "audit.idf")
        prompt = llm.stream_calls[0][-1]["content"]
        self.assertIn("[2] audit.idf", prompt)
        self.assertIn("Cleaver-Brooks", prompt)
        self.assertIn("Question: What boiler is installed?", prompt)
        self.assertEqual(llm.stream_calls[0][1], {"role": "user", "content": "hi"})

    def test_property_agent_flags_citations_of_sources_it_was_not_given(self):
        llm = FakeLLM(tokens=("Built in 1990 [1]", ", with a 2010 boiler [2][3]."))
        events = list(PropertyAgent(llm).ask(self.view, "When was it built?", []))

        self.assertIn("Sources (Only source [1] exists):", llm.stream_calls[0][-1]["content"])
        tokens = [event["text"] for event in events if event["type"] == "token"]
        self.assertEqual(
            tokens[-1],
            "\n\n**Unsupported citations:** this answer cites sources 2 and 3, but the agent was given only source 1. Treat what they "
            "support as unverified.",
        )
        self.assertEqual(events[-1]["type"], "done")

    def test_citation_warnings_name_only_numbers_beyond_the_sources(self):
        self.assertEqual(unsourced_citations("[1] [2, 4] [4] [0] [9]", 3), [0, 4, 9])
        self.assertEqual(citation_warning("Fine [1][2, 3].", 3), "")
        self.assertIn("cites source 4, but the agent was given only sources 1 to 3. Treat what it supports", citation_warning("[4]", 3))

    def test_property_agent_masks_secrets_before_the_model_sees_them(self):
        document = self.add_document(self.view, "notes.idf", "The BMS login is admin, password = Sup3rS3cretValue. The boiler is new.")
        index_document(document, FakeLLM())
        llm = FakeLLM()
        events = list(PropertyAgent(llm).ask(self.view, "boiler login", []))
        self.assertNotIn("Sup3rS3cretValue", json.dumps(llm.stream_calls))
        self.assertNotIn("Sup3rS3cretValue", json.dumps(events))

    def test_property_agent_without_documents_answers_from_the_record(self):
        events = list(PropertyAgent(FakeLLM()).ask(self.view, "What is this?", []))
        self.assertTrue(any("No documents" in event.get("text", "") for event in events))
        self.assertEqual(events[-1]["type"], "done")

    def test_the_record_gives_the_units_the_organization_shows_quantities_in(self):
        PropertyState.objects.filter(pk=self.view.state_id).update(gross_floor_area=1000, site_eui=150)

        record = property_record_text(PropertyView.objects.get(pk=self.view.pk))
        self.assertRegex(record, r"Gross Floor Area: [\d.]+ ft²")
        self.assertRegex(record, r"Site EUI: [\d.]+ kBtu/ft²/year")

        Organization.objects.filter(pk=self.org.pk).update(display_units_area="m**2", display_units_eui="kWh/m**2/year")
        record = property_record_text(PropertyView.objects.get(pk=self.view.pk))
        self.assertRegex(record, r"Gross Floor Area: [\d.]+ m²")
        self.assertRegex(record, r"Site EUI: [\d.]+ kWh/m²/year")
        # what is not a quantity has no unit
        self.assertNotRegex(record, r"Property Name: .* (ft²|m²)")

    def test_property_agent_reports_a_model_server_that_is_down(self):
        llm = FakeLLM()
        llm.chat = mock.Mock(side_effect=AgentLLMUnavailableError("Cannot reach the model server"))
        events = list(PropertyAgent(llm).ask(self.view, "boiler?", []))
        self.assertEqual(events[-1], {"type": "error", "message": "Cannot reach the model server"})

    def test_property_agent_searches_with_the_question_if_planning_fails(self):
        llm = FakeLLM()
        llm.chat = mock.Mock(side_effect=AgentLLMError("bad reply"))
        events = list(PropertyAgent(llm).ask(self.view, "boiler?", []))
        self.assertEqual(events[-1]["type"], "done")
        self.assertIn("Searching: boiler?", [event.get("text") for event in events])


@override_settings(SEED_AGENT_ENABLED=True)
class CycleWindowTests(SimpleTestCase):
    def window(self, start, end):
        first, after, adjusted = cycle_window(Cycle(name="Cycle", start=start, end=end))
        return first.date(), after.date(), adjusted

    def test_a_cycle_about_a_year_long_is_used_as_it_is(self):
        self.assertEqual(self.window(date(2023, 1, 1), date(2023, 12, 31)), (date(2023, 1, 1), date(2024, 1, 1), ""))
        self.assertEqual(self.window(date(2023, 1, 1), date(2024, 1, 1)), (date(2023, 1, 1), date(2024, 1, 2), ""))
        # a fiscal year
        self.assertEqual(self.window(date(2022, 10, 1), date(2023, 9, 30)), (date(2022, 10, 1), date(2023, 10, 1), ""))

    def test_a_cycle_longer_than_a_year_is_read_as_its_first_year(self):
        # some cycles end decades out
        self.assertEqual(self.window(date(2025, 1, 1), date(2065, 1, 1)), (date(2025, 1, 1), date(2026, 1, 1), "its first year"))
        self.assertEqual(self.window(date(2020, 3, 1), date(2022, 3, 1))[1:], (date(2021, 3, 1), "its first year"))

    def test_a_cycle_shorter_than_a_year_is_read_as_the_year_it_begins_in(self):
        for start, end in (
            (date(2024, 9, 4), date(2024, 12, 5)),
            (date(2050, 1, 1), date(2050, 1, 1)),
            (date(2023, 1, 1), date(2023, 1, 31)),
        ):
            with self.subTest(start=start):
                first, after, adjusted = self.window(start, end)
                self.assertEqual((first, after), (date(start.year, 1, 1), date(start.year + 1, 1, 1)))
                self.assertIn(f"the calendar year it begins in, {start.year}", adjusted)

    def test_months_are_named_as_a_run(self):
        self.assertEqual(month_span((6, 7, 8)), "June-August")
        self.assertEqual(month_span((12, 1, 2)), "December-February")
        self.assertEqual(month_span((7,)), "July")
        self.assertEqual(month_span((1, 7)), "January, July")
        self.assertEqual(month_span(range(1, 13)), "January-December")


class OrgAgentTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.views = {}
        for name, eui, gfa, property_type in (
            ("Alpha Tower", 50, 1000, "Office"),
            ("Beta Plaza", 80, 2000, "Retail"),
            ("Gamma Hall", 120, 3000, "Office"),
            ("Delta Center", 200, 4000, "Hospital"),
        ):
            self.views[name] = self.add_view(name, eui, gfa, property_type)
        self.eui = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="site_eui")
        self.eui_id = f"site_eui_{self.eui.id}"

    def add_view(self, name, eui, gfa, property_type, organization=None, access_level_instance=None):
        organization = organization or self.org
        prprty = FakePropertyFactory(organization=organization).get_property(access_level_instance=access_level_instance)
        state = FakePropertyStateFactory(organization=organization).get_property_state(
            property_name=name, site_eui=eui, gross_floor_area=gfa, property_type=property_type
        )
        return FakePropertyViewFactory(organization=organization).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def ask(self, plan, question="Which buildings?", access_level_instance=None, llm=None, organization=None):
        llm = llm or FakeLLM(chat_replies=[json.dumps(plan)])
        events = list(
            OrgAgent(llm).ask(
                organization or self.org,
                access_level_instance or self.org.root,
                self.cycle,
                question,
                [{"role": "user", "content": "earlier"}],
            )
        )
        by_type = {}
        for event in events:
            by_type.setdefault(event["type"], []).append(event)
        return events, by_type

    def test_filters_buildings_like_the_grid(self):
        events, by_type = self.ask(
            {"conditions": [{"field": self.eui_id, "op": ">", "value": 100}], "sort": {"field": self.eui_id, "direction": "desc"}}
        )

        result = by_type["result"][0]
        self.assertEqual(sorted(result["view_ids"]), sorted([self.views["Gamma Hall"].id, self.views["Delta Center"].id]))
        self.assertEqual((result["count"], result["total"], result["exact"], result["truncated"]), (2, 4, True, False))
        self.assertEqual(result["filter_model"], {self.eui_id: {"filterType": "number", "type": "greaterThan", "filter": 100.0}})
        self.assertEqual(result["sort"], [{"colId": self.eui_id, "sort": "desc"}])
        self.assertEqual(result["interpretation"][0]["text"], "Site EUI > 100 kBtu/ft²/year")
        self.assertEqual(result["cycle_id"], self.cycle.id)
        self.assertEqual([event["type"] for event in events if event["type"] != "status"], ["result", "token", "token", "done"])

    def test_the_fields_the_model_may_use_come_from_the_conversation_as_well_as_the_question(self):
        # a follow-up names no column, but the conversation before it does
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 100}]})])
        history = [{"role": "user", "content": "Which buildings have high occupancy?"}, {"role": "assistant", "content": "Twelve do."}]

        with mock.patch("seed.agent.org_agent.build_fields", wraps=build_fields) as fields:
            list(OrgAgent(llm).ask(self.org, self.org.root, self.cycle, "and only in Denver?", history))

        context = fields.call_args.args[1]
        self.assertIn("high occupancy", context)
        self.assertIn("Twelve do.", context)
        self.assertIn("only in Denver", context)

    def test_the_model_only_summarizes_facts(self):
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 100}]})])
        self.ask(None, llm=llm)
        facts = json.loads(llm.stream_calls[0][-1]["content"].split("Facts:\n", 1)[1])
        self.assertEqual((facts["matched"], facts["total_buildings"]), (2, 4))
        self.assertEqual([row["name"] for row in facts["top_matches"]], ["Delta Center", "Gamma Hall"])
        self.assertEqual(facts["ranges_among_matches"]["Site EUI"], {"min": 120.0, "median": 160.0, "max": 200.0, "unit": "kBtu/ft²/year"})

    def test_the_summary_prompt_masks_credentials_stored_with_a_building(self):
        self.add_view("Vault password = hunter2hunter2", 300, 5000, "Office")
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 250}]})])
        self.ask(None, llm=llm)

        prompt = llm.stream_calls[0][-1]["content"]
        self.assertIn("Vault", prompt)
        self.assertIn("[REDACTED]", prompt)
        self.assertNotIn("hunter2hunter2", prompt)

    def test_relative_words_become_numbers(self):
        _, by_type = self.ask({"conditions": [{"field": self.eui_id, "op": "top_percent", "value": 25}]})
        result = by_type["result"][0]
        self.assertEqual(result["view_ids"], [self.views["Delta Center"].id])
        condition = result["filter_model"][self.eui_id]
        self.assertEqual((condition["type"], condition["filter"]), ("greaterThanOrEqual", 140.0))
        self.assertEqual(result["interpretation"][0]["kind"], "percentile")
        self.assertIn("top 25%", result["interpretation"][0]["text"])

    def test_what_was_assumed_or_not_applied_comes_with_the_result(self):
        plan = {"conditions": [{"field": self.eui_id, "op": "top_percent", "value": 10}], "unsupported": "the East region"}
        _, by_type = self.ask(plan)
        result = by_type["result"][0]
        self.assertEqual(result["could_not_express"], "the East region")
        self.assertEqual(len(result["assumptions"]), 1)
        self.assertIn("“large” was read as the top 10%", result["assumptions"][0])

    def test_text_and_several_conditions(self):
        _, by_type = self.ask(
            {
                "conditions": [
                    {"field": self.eui_id, "op": "between", "value": 40, "value_to": 130},
                    {
                        "field": f"property_type_{Column.objects.get(organization=self.org, table_name='PropertyState', column_name='property_type').id}",
                        "op": "=",
                        "value": "office",
                    },
                ]
            }
        )
        self.assertEqual(sorted(by_type["result"][0]["view_ids"]), sorted([self.views["Alpha Tower"].id, self.views["Gamma Hall"].id]))

    def test_any_of_several_words_in_one_field(self):
        type_id = f"property_type_{Column.objects.get(organization=self.org, table_name='PropertyState', column_name='property_type').id}"
        _, by_type = self.ask({"conditions": [{"field": type_id, "op": "contains_any", "value": ["office", "hospital"]}]})
        result = by_type["result"][0]
        self.assertEqual(sorted(result["view_ids"]), sorted(self.views[name].id for name in ("Alpha Tower", "Gamma Hall", "Delta Center")))
        self.assertEqual(result["filter_model"][type_id]["operator"], "OR")
        self.assertEqual(result["interpretation"][0]["text"], "Property Type contains any of “office”, “hospital”")

        # "any of" cannot share a field with another condition: a grid filter has a single operator
        _, by_type = self.ask(
            {
                "conditions": [
                    {"field": type_id, "op": "contains_any", "value": ["office"]},
                    {"field": type_id, "op": "contains", "value": "x"},
                ]
            }
        )
        self.assertNotIn("result", by_type)
        self.assertIn("any of", by_type["error"][0]["message"])

    def test_only_buildings_the_user_may_see_are_used(self):
        child_property = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.child_level_instance)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name="Child Annex", site_eui=300)
        child_view = FakePropertyViewFactory(organization=self.org).get_property_view(prprty=child_property, cycle=self.cycle, state=state)
        other_org, _, _ = create_organization(self.superuser, "someone-elses-org")
        self.add_view("Foreign Tower", 999, 1, "Office", organization=other_org)

        plan = {"conditions": [{"field": self.eui_id, "op": ">", "value": 10}]}
        _, root = self.ask(plan)
        self.assertEqual(root["result"][0]["total"], 5)
        self.assertNotIn("Foreign Tower", json.dumps(root))

        llm = FakeLLM(chat_replies=[json.dumps(plan)])
        _, child = self.ask(plan, access_level_instance=self.child_level_instance, llm=llm)
        self.assertEqual((child["result"][0]["view_ids"], child["result"][0]["total"]), ([child_view.id], 1))
        self.assertNotIn("Alpha Tower", json.dumps(llm.stream_calls))
        self.assertNotIn("Delta Center", json.dumps(llm.stream_calls))
        self.assertEqual(scoped_views(self.org, self.child_level_instance, self.cycle).count(), 1)

    def test_other_cycles_are_not_searched(self):
        other_cycle = Cycle.objects.create(organization=self.org, name="2022", start=date(2022, 1, 1), end=date(2022, 12, 31))
        self.assertEqual(scoped_views(self.org, self.org.root, other_cycle).count(), 0)

    def test_bad_plans_become_errors(self):
        for plan in (
            {"conditions": [{"field": "owner_id", "op": ">", "value": 1}]},
            {"conditions": []},
            {"conditions": [{"field": self.eui_id, "op": ">", "value": "lots"}]},
        ):
            with self.subTest(plan=plan):
                llm = FakeLLM(chat_replies=[json.dumps(plan), json.dumps(plan)])
                events, by_type = self.ask(plan, llm=llm)
                self.assertEqual(events[-1]["type"], "error")
                self.assertNotIn("result", by_type)

    def test_the_model_gets_one_retry_for_an_invalid_plan(self):
        bad = json.dumps({"conditions": [{"field": "nope", "op": ">", "value": 1}]})
        good = json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 100}]})
        llm = FakeLLM(chat_replies=[bad, good])
        _, by_type = self.ask(None, llm=llm)
        self.assertEqual(by_type["result"][0]["count"], 2)
        self.assertEqual(len(llm.chat_calls), 2)
        self.assertIn("couldn't match", llm.chat_calls[1][-1]["content"])

    def test_a_summary_is_written_even_if_the_model_fails_after_planning(self):
        llm = FakeLLM(
            chat_replies=[json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 100}]})], stream_error=AgentLLMError("boom")
        )
        events, by_type = self.ask(None, llm=llm)
        self.assertEqual(by_type["result"][0]["count"], 2)
        self.assertIn("2 of 4 buildings", "".join(event["text"] for event in by_type["token"]))
        self.assertEqual(events[-1]["type"], "done")

    def test_a_summary_that_breaks_off_is_followed_by_the_plain_one(self):
        class BreaksOff(FakeLLM):
            def stream(self, messages, *, temperature=0.2, max_tokens=2000):
                yield "Two buildi"
                raise AgentLLMError("The model server stopped before completing its answer. Try again.")

        llm = BreaksOff(chat_replies=[json.dumps({"conditions": [{"field": self.eui_id, "op": ">", "value": 100}]})])
        events, by_type = self.ask(None, llm=llm)
        self.assertTrue(by_type["token"][1]["text"].startswith("\n\n"), by_type["token"])
        self.assertIn("2 of 4 buildings", by_type["token"][1]["text"])
        self.assertEqual(events[-1]["type"], "done")

    def add_readings(self, name, readings, meter_type=Meter.ELECTRICITY, **meter_fields):
        meter = Meter.objects.create(property=self.views[name].property, type=meter_type, source=Meter.GREENBUTTON, **meter_fields)
        for start, end, kbtu in readings:
            MeterReading.objects.create(meter=meter, start_time=start, end_time=end, reading=kbtu, conversion_factor=1)
        return meter

    def summer_energy(self, name):
        """The building's kBtu in June-August of the cycle"""
        property_id = self.views[name].property_id
        data = metric_data(METRICS["summer_energy"], [property_id], self.cycle)
        if data is None:
            raise AssertionError(f"no readings for {name}")
        return data.values[property_id]

    def facts_of(self, llm):
        return json.loads(llm.stream_calls[0][-1]["content"].split("Facts:\n", 1)[1])

    def test_meter_metrics_filter_by_season(self):
        # kBtu in each month of June-August, and of December-February
        for name, summer, winter in (("Alpha Tower", 1700, 40), ("Beta Plaza", 100, 3000), ("Gamma Hall", 2400, 2700)):
            self.add_readings(name, monthly(2023, {6: summer, 7: summer, 8: summer, 1: winter, 2: winter, 12: winter}))
        # a reading of another cycle and a water meter must not count
        self.add_readings("Beta Plaza", monthly(2022, {6: 99999, 7: 99999, 8: 99999}), Meter.ELECTRICITY)
        self.add_readings("Beta Plaza", monthly(2023, {6: 99999, 7: 99999, 8: 99999}), Meter.POTABLE_INDOOR)

        _, by_type = self.ask({"conditions": [{"field": "summer_energy", "op": ">=", "value": 4000}]})
        result = by_type["result"][0]
        self.assertEqual(sorted(result["view_ids"]), sorted([self.views["Alpha Tower"].id, self.views["Gamma Hall"].id]))
        self.assertFalse(result["exact"])
        self.assertEqual(result["filter_model"], {})
        self.assertEqual(result["interpretation"][0]["text"], "Summer energy use (2023) >= 4,000 kBtu")

        _, by_type = self.ask({"conditions": [{"field": "summer_energy", "op": "top_percent", "value": 40}]})
        self.assertEqual(by_type["result"][0]["view_ids"], [self.views["Gamma Hall"].id])

        _, by_type = self.ask({"conditions": [{"field": "winter_energy", "op": ">", "value": 8500}]})
        self.assertEqual(by_type["result"][0]["view_ids"], [self.views["Beta Plaza"].id])

    def test_a_percentile_of_energy_use_keeps_the_buildings_it_ranks(self):
        # 100.006 kBtu, which rounded to 100.01 (or, for the bottom, to 100.00) would be left out of its own ranking
        self.add_readings("Alpha Tower", monthly(2023, {6: 33.3353, 7: 33.3353, 8: 33.3354}))

        for op in ("top_percent", "bottom_percent"):
            with self.subTest(op=op):
                _, by_type = self.ask({"conditions": [{"field": "summer_energy", "op": op, "value": 10}]})
                self.assertEqual(by_type["result"][0]["view_ids"], [self.views["Alpha Tower"].id])

    def test_the_answer_says_what_the_energy_use_assumes(self):
        for name in ("Alpha Tower", "Beta Plaza"):
            self.add_readings(name, monthly(2023, {6: 500, 7: 500, 8: 500}))
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": "top_percent"}]})])
        self.ask(None, llm=llm)

        facts = self.facts_of(llm)
        self.assertEqual(facts["meter_readings"], {"Summer energy use": {"period": "2023", "buildings_with_readings": 2}})
        for note in ("(all fuels, in kBtu), not per square foot", "Summer was read as June-August.", "“large” was read as the top 10%"):
            self.assertTrue(any(note in item for item in facts["assumptions"]), (note, facts["assumptions"]))

    def test_readings_are_shared_among_the_months_they_cover(self):
        # bills that run from the 16th to the 16th, at 100, 200, 300 and 400 kBtu a day
        bills = [
            (local(2023, 5, 16), local(2023, 6, 16), 31 * 100),
            (local(2023, 6, 16), local(2023, 7, 16), 30 * 200),
            (local(2023, 7, 16), local(2023, 8, 16), 31 * 300),
            (local(2023, 8, 16), local(2023, 9, 16), 31 * 400),
        ]
        self.add_readings("Alpha Tower", bills)

        # June: 15 days at 100 and 15 at 200; July: 15 at 200 and 16 at 300; August: 15 at 300 and 16 at 400
        self.assertEqual(self.summer_energy("Alpha Tower"), pytest.approx(4500 + 7800 + 10900))

    def test_a_reading_that_covers_a_year_is_spread_over_its_days(self):
        self.add_readings("Alpha Tower", [(local(2023, 1), local(2024, 1), 365_000)])

        self.assertEqual(self.summer_energy("Alpha Tower"), pytest.approx(92_000))

    def test_every_energy_meter_adds_up_but_not_what_a_meter_sends_away(self):
        self.add_readings("Alpha Tower", monthly(2023, {6: 100, 7: 100, 8: 100}), Meter.ELECTRICITY)
        self.add_readings("Alpha Tower", monthly(2023, {6: 10, 7: 10, 8: 10}), Meter.NATURAL_GAS)
        self.add_readings("Alpha Tower", monthly(2023, {6: 9999, 7: 9999, 8: 9999}), Meter.ELECTRICITY, connection_type=Meter.EXPORTED)

        self.assertEqual(self.summer_energy("Alpha Tower"), pytest.approx(330))

    def test_a_building_missing_a_month_is_left_out_rather_than_taken_for_a_low_user(self):
        self.add_readings("Alpha Tower", monthly(2023, {6: 500, 7: 500, 8: 500}))
        self.add_readings("Beta Plaza", monthly(2023, {6: 1, 7: 1}))
        # readings for most of a month are enough, readings for a few days are not
        self.add_readings("Gamma Hall", [*monthly(2023, {6: 5, 7: 5}), (local(2023, 8, 1), local(2023, 8, 4), 5)])
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": ">=", "value": 0}]})])
        _, by_type = self.ask(None, llm=llm)

        self.assertEqual(by_type["result"][0]["view_ids"], [self.views["Alpha Tower"].id])
        facts = self.facts_of(llm)
        self.assertIn("2 buildings with readings for only some of those months or fuels were left out.", facts["assumptions"])
        self.assertEqual(facts["meter_readings"]["Summer energy use"]["buildings_with_readings"], 1)

    def test_a_building_missing_a_fuel_is_left_out_rather_than_taken_for_a_low_user(self):
        year = dict.fromkeys(range(1, 13), 100)
        for name in ("Alpha Tower", "Beta Plaza", "Gamma Hall"):
            self.add_readings(name, monthly(2023, year))
        self.add_readings("Alpha Tower", monthly(2023, year), Meter.NATURAL_GAS)
        # gas readings that stop within the summer, and before it
        self.add_readings("Beta Plaza", monthly(2023, dict.fromkeys(range(1, 7), 100)), Meter.NATURAL_GAS)
        self.add_readings("Gamma Hall", monthly(2023, dict.fromkeys(range(1, 4), 100)), Meter.NATURAL_GAS)
        # gas that ended before the year is not missing from it
        self.add_readings("Delta Center", monthly(2023, year))
        self.add_readings("Delta Center", monthly(2022, year), Meter.NATURAL_GAS)

        for metric in ("summer_energy", "annual_energy"):
            with self.subTest(metric=metric):
                data = metric_data(METRICS[metric], [view.property_id for view in self.views.values()], self.cycle)
                assert data is not None
                self.assertEqual(set(data.values), {self.views[name].property_id for name in ("Alpha Tower", "Delta Center")})
                self.assertEqual(data.partial, 2)

    def test_electricity_that_is_relabeled_is_one_fuel(self):
        self.add_readings("Alpha Tower", monthly(2023, dict.fromkeys(range(1, 8), 100)), Meter.ELECTRICITY_UNKNOWN)
        self.add_readings("Alpha Tower", monthly(2023, dict.fromkeys(range(8, 13), 100)), Meter.ELECTRICITY_GRID)

        self.assertEqual(self.summer_energy("Alpha Tower"), pytest.approx(300))

    def test_a_meter_replaced_by_another_of_its_fuel_leaves_no_gap(self):
        self.add_readings("Alpha Tower", monthly(2023, dict.fromkeys(range(1, 8), 100)))
        self.add_readings("Alpha Tower", monthly(2023, dict.fromkeys(range(8, 13), 100)))

        self.assertEqual(self.summer_energy("Alpha Tower"), pytest.approx(300))

    def test_the_closest_year_with_readings_is_used_when_the_cycle_has_none(self):
        # nothing in 2023, but two years either side; 2022 and 2024 are equally close, so the earlier one is used
        self.add_readings("Alpha Tower", [*monthly(2021, {6: 9, 7: 9, 8: 9}), *monthly(2022, {6: 1000, 7: 1000, 8: 1000})])
        self.add_readings("Alpha Tower", monthly(2024, {6: 7, 7: 7, 8: 7}), Meter.NATURAL_GAS)
        self.add_readings("Beta Plaza", monthly(2022, {6: 100, 7: 100, 8: 100}))
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": ">", "value": 1000}]})])
        _, by_type = self.ask(None, llm=llm)

        result = by_type["result"][0]
        self.assertEqual(result["view_ids"], [self.views["Alpha Tower"].id])
        self.assertEqual(result["interpretation"][0]["text"], "Summer energy use (June-August 2022) > 1,000 kBtu")
        facts = self.facts_of(llm)
        self.assertEqual(facts["meter_readings"]["Summer energy use"]["period"], "June-August 2022")
        self.assertTrue(any("used June-August 2022, the closest year that has them" in item for item in facts["assumptions"]), facts)

    def test_the_cycle_is_used_when_it_has_readings(self):
        self.add_readings("Alpha Tower", [*monthly(2022, {6: 9, 7: 9, 8: 9}), *monthly(2023, {6: 1000, 7: 1000, 8: 1000})])
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": ">", "value": 100}]})])
        self.ask(None, llm=llm)

        facts = self.facts_of(llm)
        self.assertEqual(facts["meter_readings"]["Summer energy use"]["period"], "2023")
        self.assertFalse(any("closest year" in item for item in facts["assumptions"]))

    def measured(self, metric, name, cycle):
        """The metric's data for the building in the cycle"""
        data = metric_data(metric, [self.views[name].property_id], cycle)
        if data is None:
            raise AssertionError(f"no readings for {name}")
        return data

    def test_a_year_is_found_from_the_months_a_reading_covers_not_the_one_it_starts_in(self):
        # an annual bill from January starts outside the summer, but covers it
        later = Cycle.objects.create(organization=self.org, name="2024", start=date(2024, 1, 1), end=date(2024, 12, 31))
        self.add_readings("Alpha Tower", [(local(2023, 1), local(2024, 1), 365_000)])

        data = self.measured(METRICS["summer_energy"], "Alpha Tower", later)

        self.assertEqual((data.period.label, data.period.other_year), ("June-August 2023", True))
        self.assertEqual(data.values[self.views["Alpha Tower"].property_id], pytest.approx(92_000))

    def test_a_cycle_that_does_not_begin_on_a_month_is_read_as_whole_months(self):
        # a year from July 15 holds no whole July, so the months nearest its dates are read: July 2023 to June 2024
        mid_year = Cycle.objects.create(organization=self.org, name="Mid-year", start=date(2023, 7, 15), end=date(2024, 7, 14))
        self.add_readings("Alpha Tower", [*monthly(2023, {7: 700, 8: 800}), *monthly(2024, {6: 600, 7: 99999})])

        data = self.measured(months_metric([7]), "Alpha Tower", mid_year)

        self.assertEqual(data.values[self.views["Alpha Tower"].property_id], pytest.approx(700))
        self.assertEqual((data.period.whole_months, data.period.other_year), ("July 2023 to June 2024", False))

        for view in self.views.values():
            view.cycle = mid_year
            view.save()
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": ">", "value": 0}]})])
        list(OrgAgent(llm).ask(self.org, self.org.root, mid_year, "Which buildings have large summer energy use?"))
        note = "Mid-year does not begin and end on the first of a month, so I read whole months: July 2023 to June 2024."
        self.assertIn(note, self.facts_of(llm)["assumptions"])

    def test_a_cycle_that_begins_on_a_month_needs_no_note_about_whole_months(self):
        self.add_readings("Alpha Tower", monthly(2023, {6: 500, 7: 500, 8: 500}))

        self.assertEqual(self.measured(METRICS["summer_energy"], "Alpha Tower", self.cycle).period.whole_months, "")

    def test_a_cycle_that_is_not_a_year_long_is_read_as_a_year_and_the_answer_says_so(self):
        # a compliance cycle of one month: summer is that calendar year's
        short = Cycle.objects.create(organization=self.org, name="Compliance", start=date(2023, 1, 1), end=date(2023, 1, 31))
        for view in self.views.values():
            view.cycle = short
            view.save()
        self.add_readings("Alpha Tower", monthly(2023, {6: 500, 7: 500, 8: 500}))
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "summer_energy", "op": ">", "value": 0}]})])
        list(OrgAgent(llm).ask(self.org, self.org.root, short, "Which buildings have large summer energy use?"))

        facts = self.facts_of(llm)
        self.assertIn("Compliance is not a year long, so I used the calendar year it begins in, 2023.", facts["assumptions"])
        self.assertEqual(facts["meter_readings"]["Summer energy use"]["buildings_with_readings"], 1)

    def test_a_cycle_without_buildings_is_not_searched(self):
        empty = Cycle.objects.create(organization=self.org, name="2030", start=date(2030, 1, 1), end=date(2030, 12, 31))
        events = list(OrgAgent(FakeLLM()).ask(self.org, self.org.root, empty, "Which buildings have large summer energy use?"))

        self.assertEqual(events, [{"type": "error", "message": "2030 has no buildings that you can see. Choose another cycle."}])

    def test_it_says_so_when_no_building_has_readings_for_the_months(self):
        self.add_readings("Alpha Tower", monthly(2023, {1: 5, 2: 5, 12: 5}))
        _, by_type = self.ask({"conditions": [{"field": "summer_energy", "op": "top_percent"}]})

        self.assertEqual(
            by_type["error"][0]["message"],
            "No building has meter readings for every month of June-August, for every fuel, in any year, so I can't use summer energy use.",
        )
        self.assertNotIn("result", by_type)

    def test_energy_use_in_chosen_months(self):
        for name, july, august in (("Alpha Tower", 900, 10), ("Beta Plaza", 100, 800), ("Gamma Hall", 300, 700)):
            self.add_readings(name, monthly(2023, {7: july, 8: august}))
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": [{"field": "energy_use", "months": ["July"], "op": ">", "value": 250}]})])
        _, by_type = self.ask(None, llm=llm)

        result = by_type["result"][0]
        self.assertEqual(sorted(result["view_ids"]), sorted([self.views["Alpha Tower"].id, self.views["Gamma Hall"].id]))
        self.assertEqual(result["interpretation"][0]["text"], "Energy use in July (2023) > 250 kBtu")
        facts = self.facts_of(llm)
        self.assertEqual(list(facts["meter_readings"]), ["Energy use in July"])
        self.assertFalse(any("was read as" in item for item in facts["assumptions"]))

        _, by_type = self.ask({"conditions": [{"field": "energy_use", "months": [7, 8], "op": "top_percent", "value": 40}]})
        self.assertEqual(by_type["result"][0]["interpretation"][0]["text"][:30], "Energy use in July-August (202")
        self.assertEqual(by_type["result"][0]["view_ids"], [self.views["Gamma Hall"].id])


@override_settings(SEED_AGENT_ENABLED=True)
class AgentViewTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.root_view = self.add_view("Root Tower", self.org.root)
        self.child_view = self.add_view("Child Annex", self.child_level_instance)
        self.llm = FakeLLM(chat_replies=['{"question": "boiler?", "queries": ["boiler"]}'])
        for target in ("seed.agent.property_agent.AgentLLM", "seed.agent.org_agent.AgentLLM"):
            patcher = mock.patch(target, return_value=self.llm)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add_view(self, name, access_level_instance, organization=None):
        organization = organization or self.org
        prprty = FakePropertyFactory(organization=organization).get_property(access_level_instance=access_level_instance)
        state = FakePropertyStateFactory(organization=organization).get_property_state(property_name=name, site_eui=150)
        return FakePropertyViewFactory(organization=organization).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def url(self, name, organization=None, **kwargs):
        return reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={(organization or self.org).id}"

    def post(self, name, data, organization=None, **kwargs):
        return self.client.post(self.url(name, organization, **kwargs), data=json.dumps(data), content_type="application/json")

    def test_status_reports_the_model_server(self):
        status = {"reachable": True, "chat_model": "fake-model", "embedding_model": "embed", "semantic_search": True, "error": None}
        with mock.patch("seed.views.v4.agent.AgentLLM") as llm_class:
            llm_class.return_value.status.return_value = dict(status)
            llm_class.return_value.is_local = True
            response = self.client.get(self.url("agent-status"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["llm"], {**{k: v for k, v in status.items() if k != "error"}, "location": "local"})
        self.assertTrue(response.json()["enabled"])
        self.assertTrue(response.json()["server_enabled"])

    def test_status_says_whether_the_server_is_set_up_apart_from_the_organizations_switch(self):
        with override_settings(SEED_AGENT_ENABLED=False):
            server_off = self.client.get(self.url("agent-status")).json()
        agent = OrganizationAgent.for_organization(self.org)
        agent.enabled = False
        agent.save()
        owner_off = self.client.get(self.url("agent-status")).json()

        self.assertEqual((server_off["server_enabled"], server_off["enabled"]), (False, False))
        self.assertEqual(server_off["message"], "The SEED Agent is not set up on this server.")
        self.assertEqual((owner_off["server_enabled"], owner_off["enabled"]), (True, False))
        self.assertEqual(owner_off["message"], "The SEED Agent is not enabled.")

    def test_status_is_quiet_when_disabled(self):
        with override_settings(SEED_AGENT_ENABLED=False):
            response = self.client.get(self.url("agent-status"))
        self.assertEqual(response.json()["enabled"], False)
        self.assertIsNone(response.json()["llm"])

    def test_status_says_why_the_model_server_is_refused(self):
        with override_settings(SEED_AGENT_LLM_URL="https://8.8.8.8/v1"):
            response = self.client.get(self.url("agent-status"))
        self.assertIsNone(response.json()["llm"])
        self.assertIn("must run on this computer", response.json()["message"])

    def test_everything_else_is_not_found_when_disabled(self):
        with override_settings(SEED_AGENT_ENABLED=False):
            for response in (
                self.client.get(self.url("documents", property_view_id=self.root_view.id)),
                self.post("ask-property", {"question": "boiler?"}, property_view_id=self.root_view.id),
                self.post("ask-inventory", {"question": "big?", "cycle_id": self.cycle.id}),
                self.post("reindex", {}, property_view_id=self.root_view.id),
            ):
                self.assertEqual(response.status_code, 404)

    def test_requires_login(self):
        self.client.logout()
        self.assertIn(self.client.get(self.url("agent-status")).status_code, (401, 403))
        self.assertIn(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.root_view.id).status_code, (401, 403))

    def test_ask_property_streams_ndjson(self):
        response = self.post("ask-property", {"question": "boiler?", "history": []}, property_view_id=self.root_view.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/x-ndjson")
        self.assertEqual(response["X-Accel-Buffering"], "no")
        events = read_events(response)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual("".join(event["text"] for event in events if event["type"] == "token"), "An answer [1].")

    def test_questions_are_validated(self):
        for body in ({}, {"question": ""}, {"question": "x" * 1001}, {"question": 7}):
            with self.subTest(body=body):
                self.assertEqual(self.post("ask-property", body, property_view_id=self.root_view.id).status_code, 400)
        self.assertEqual(
            self.post("ask-inventory", {"question": "big?", "cycle_id": self.cycle.id, "inventory_type": "taxlots"}).status_code, 400
        )

    def test_documents_report_what_was_read(self):
        read = InventoryDocument.objects.create(
            property=self.root_view.property,
            filename="a.idf",
            file_type=InventoryDocument.IDF,
            file=SimpleUploadedFile("a.idf", b"boiler " * 50),
        )
        index_document(read, FakeLLM())
        InventoryDocument.objects.create(
            property=self.root_view.property, filename="b.dxf", file_type=InventoryDocument.DXF, file=SimpleUploadedFile("b.dxf", b"0")
        )
        InventoryDocument.objects.create(
            property=self.child_view.property, filename="child.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("c.idf", b"x")
        )

        documents = self.client.get(self.url("documents", property_view_id=self.root_view.id)).json()["documents"]

        by_name = {document["filename"]: document for document in documents}
        self.assertEqual(set(by_name), {"a.idf", "b.dxf"})
        self.assertEqual((by_name["a.idf"]["status"], by_name["a.idf"]["file_type"]), ("indexed", "IDF"))
        self.assertGreater(by_name["a.idf"]["chunk_count"], 0)
        self.assertEqual((by_name["b.dxf"]["status"], by_name["b.dxf"]["chunk_count"]), ("unsupported", 0))

    def test_reindex_queues_the_propertys_documents(self):
        for property_view in (self.root_view, self.child_view):
            InventoryDocument.objects.create(
                property=property_view.property, filename="a.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("a.idf", b"x")
            )
        with mock.patch("seed.agent.tasks.index_inventory_document") as task:
            response = self.post("reindex", {}, property_view_id=self.root_view.id)
        self.assertEqual((response.status_code, response.json()), (202, {"queued": 1}))
        task.delay.assert_called_once_with(self.root_view.property.inventory_documents.get().id)

    def test_a_viewer_can_ask_but_not_reindex(self):
        viewer = User.objects.create_user("viewer@demo.com", password="test_pass")
        self.org.add_member(viewer, self.org.root.id, ROLE_VIEWER)
        self.client.login(username="viewer@demo.com", password="test_pass")
        with mock.patch("seed.agent.tasks.index_inventory_document") as task:
            self.assertEqual(self.post("reindex", {}, property_view_id=self.root_view.id).status_code, 403)
        task.delay.assert_not_called()
        self.assertEqual(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.root_view.id).status_code, 200)

    def test_a_member_of_a_sibling_access_level_is_denied(self):
        self.login_as_child_member()
        for response in (
            self.post("ask-property", {"question": "boiler?"}, property_view_id=self.root_view.id),
            self.client.get(self.url("documents", property_view_id=self.root_view.id)),
            self.post("reindex", {}, property_view_id=self.root_view.id),
        ):
            self.assertIn(response.status_code, (403, 404))
            self.assertNotIn(b"Root Tower", response.getvalue() if hasattr(response, "getvalue") else b"".join(response.streaming_content))
        self.assertEqual(self.llm.stream_calls, [])
        self.assertEqual(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.child_view.id).status_code, 200)

    def test_another_organizations_users_and_properties_are_denied(self):
        other_user = User.objects.create_user("outsider@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "outsider-org")
        self.client.login(username="outsider@demo.com", password="test_pass")
        # naming their own organization, and naming the property's
        for organization in (other_org, self.org):
            for response in (
                self.post("ask-property", {"question": "boiler?"}, organization=organization, property_view_id=self.root_view.id),
                self.client.get(self.url("documents", organization=organization, property_view_id=self.root_view.id)),
                self.post("ask-inventory", {"question": "big?", "cycle_id": self.cycle.id}, organization=organization),
            ):
                self.assertIn(response.status_code, (403, 404))
        self.assertEqual(self.llm.stream_calls, [])

    def test_the_inventory_agent_answers_from_the_users_own_buildings(self):
        eui = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="site_eui")
        plan = {"conditions": [{"field": f"site_eui_{eui.id}", "op": ">", "value": 100}]}
        self.llm.chat_replies = [json.dumps(plan)]
        self.login_as_child_member()

        events = read_events(self.post("ask-inventory", {"question": "which have a high EUI?", "cycle_id": self.cycle.id}))

        result = next(event for event in events if event["type"] == "result")
        self.assertEqual((result["view_ids"], result["total"]), ([self.child_view.id], 1))
        self.assertNotIn("Root Tower", json.dumps(self.llm.stream_calls))

    def test_the_inventory_agent_refuses_another_organizations_cycle(self):
        other_user = User.objects.create_user("outsider@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "outsider-org")
        foreign_cycle = Cycle.objects.create(organization=other_org, name="Theirs", start=date(2023, 1, 1), end=date(2023, 12, 31))
        for cycle_id in (foreign_cycle.id, 0, "x", None):
            with self.subTest(cycle_id=cycle_id):
                self.assertEqual(self.post("ask-inventory", {"question": "big?", "cycle_id": cycle_id}).status_code, 404)
        self.assertEqual(self.llm.chat_calls, [])

    def test_uploading_a_document_queues_it_for_reading(self):
        def upload():
            with self.captureOnCommitCallbacks(execute=True):
                return InventoryDocument.objects.create(
                    property=self.root_view.property,
                    filename="a.idf",
                    file_type=InventoryDocument.IDF,
                    file=SimpleUploadedFile("a.idf", b"x"),
                )

        with mock.patch("seed.agent.tasks.index_inventory_document.delay") as delay:
            document = upload()
            delay.assert_called_once_with(document.id)
            document.save()  # later saves do not read it again
            delay.assert_called_once()
        with override_settings(SEED_AGENT_ENABLED=False), mock.patch("seed.agent.tasks.index_inventory_document.delay") as delay:
            upload()
            delay.assert_not_called()
