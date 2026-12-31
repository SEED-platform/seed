"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The tokens the SEED Agent spends are counted per organization and user, and only superusers can see them.
"""

import json
import socket
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.knowledge import index_source
from seed.agent.llm import CUT_OFF_NOTE, UNREADABLE_REPLY, AgentLLM, AgentLLMError, AgentLLMUnavailableError, LLMConfig
from seed.agent.metering import UsageMeter, estimate_tokens, reported_tokens
from seed.agent.usage import token_usage
from seed.models import AgentKnowledgeSource, AgentUsage, Column, Cycle, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization
from seed.views.v4.agent import metered

CHAT_USAGE = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}


class ScriptedModelServer:
    """A model server on this computer that replies as scripted and remembers what it was sent"""

    def __init__(
        self, test, *, usage=CHAT_USAGE, embedding_usage=None, thinks_up_to=0, answer_ends="stop", fails_with=None, drops_stream=False
    ):
        self.requests = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.requests.append((self.path, body))
                # A thinking model: a budget of `thinks_up_to` tokens or less is all spent on thinking, and nothing is answered
                still_thinking = body.get("max_tokens", 0) <= thinks_up_to
                try:
                    if fails_with:  # (HTTP status, reply body)
                        self.send_response(fails_with[0])
                        self.send_header("Content-Length", str(len(fails_with[1])))
                        self.end_headers()
                        self.wfile.write(fails_with[1].encode())
                    elif self.path.endswith("/embeddings"):
                        rows = [{"index": index, "embedding": [1.0, 0.0]} for index, _ in enumerate(body["input"])]
                        self.send_json({"data": rows, **({"usage": embedding_usage} if embedding_usage is not None else {})})
                    elif body.get("stream"):
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.end_headers()
                        if still_thinking:
                            self.send_event({"choices": [{"delta": {"reasoning_content": "Let me think"}}]})
                            self.send_event({"choices": [{"delta": {}, "finish_reason": "length"}]})
                        else:
                            for piece in ("Hel", "lo ", "there"):
                                self.send_event({"choices": [{"delta": {"content": piece}}]})
                            if drops_stream:  # the connection closes before the server says the answer is finished
                                return
                            self.send_event({"choices": [{"delta": {}, "finish_reason": answer_ends}]})
                        # Like OpenAI and LM Studio: the usage is the last chunk, and only when it was asked for
                        if usage and body.get("stream_options", {}).get("include_usage"):
                            self.send_event({"choices": [], "usage": usage})
                        self.wfile.write(b"data: [DONE]\n\n")
                    elif still_thinking:
                        message = {"content": "", "reasoning_content": "Let me think"}
                        self.send_json(
                            {"choices": [{"message": message, "finish_reason": "length"}], **({"usage": usage} if usage else {})}
                        )
                    else:
                        message = {"content": "Hello there"}
                        self.send_json(
                            {"choices": [{"message": message, "finish_reason": answer_ends}], **({"usage": usage} if usage else {})}
                        )
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the reader stopped early

            def send_json(self, reply):
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def send_event(self, event):
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
                self.wfile.flush()

            def log_message(self, format, *args):  # noqa: A002
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)

    def llm(self, meter, **config) -> AgentLLM:
        url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        return AgentLLM(LLMConfig(base_url=url, chat_model="chat-model", embed_model="embed-model", **config), meter=meter)


class MeteringTokenTests(SimpleTestCase):
    def test_tokens_are_estimated_from_characters(self):
        self.assertEqual([estimate_tokens(n) for n in (0, 1, 4, 5, 400)], [0, 1, 1, 2, 100])

    def test_only_positive_counts_from_the_server_are_reports(self):
        self.assertEqual(reported_tokens({"prompt_tokens": 12, "completion_tokens": 3}), (12, 3))
        self.assertEqual(reported_tokens({"prompt_tokens": 7, "total_tokens": 7}), (7, 0))  # embeddings have no completion
        # LM Studio sends zeros for embeddings, other servers send nothing, and a wrong type is no report
        for usage in (
            None,
            {},
            [],
            "12",
            {"prompt_tokens": 0, "completion_tokens": 0},
            {"prompt_tokens": -1},
            {"prompt_tokens": "9"},
            {"prompt_tokens": True},
        ):
            self.assertIsNone(reported_tokens(usage), usage)


class ModelClientMeteringTests(SimpleTestCase):
    """What the client adds to the meter, against a real (local) HTTP server"""

    def setUp(self):
        self.meter = UsageMeter(1, None, AgentUsage.PROPERTY_QUESTION)
        self.messages = [{"role": "user", "content": "x" * 400}]  # 100 tokens, when estimated
        # no database here, so no budget to look up (test_agent_budget has those)
        self.enterContext(mock.patch.object(UsageMeter, "budget_spent", return_value=False))

    def test_a_chat_call_counts_the_tokens_the_server_reports(self):
        reply = ScriptedModelServer(self).llm(self.meter).chat(self.messages)

        self.assertEqual(reply, "Hello there")
        self.assertEqual((self.meter.chat_calls, self.meter.prompt_tokens, self.meter.completion_tokens), (1, 120, 30))
        self.assertEqual((self.meter.chat_model, self.meter.estimated_calls), ("chat-model", 0))

    def test_a_chat_call_is_estimated_when_the_server_reports_nothing(self):
        ScriptedModelServer(self, usage=None).llm(self.meter).chat(self.messages)

        # 400 characters sent, "Hello there" (11) received
        self.assertEqual((self.meter.prompt_tokens, self.meter.completion_tokens, self.meter.estimated_calls), (100, 3, 1))

    def test_a_streamed_reply_counts_the_usage_chunk_and_still_streams_the_text(self):
        server = ScriptedModelServer(self)

        pieces = list(server.llm(self.meter).stream(self.messages))

        self.assertEqual(pieces, ["Hel", "lo ", "there"])  # the usage chunk has no text and is no error
        self.assertEqual((self.meter.chat_calls, self.meter.prompt_tokens, self.meter.completion_tokens), (1, 120, 30))
        self.assertEqual(self.meter.estimated_calls, 0)
        self.assertEqual(server.requests[0][1]["stream_options"], {"include_usage": True})

    def test_a_streamed_reply_is_estimated_when_no_usage_arrives(self):
        list(ScriptedModelServer(self, usage=None).llm(self.meter).stream(self.messages))

        self.assertEqual((self.meter.prompt_tokens, self.meter.completion_tokens, self.meter.estimated_calls), (100, 3, 1))

    def test_a_reader_that_stops_early_is_still_charged_for_what_was_generated(self):
        stream = ScriptedModelServer(self).llm(self.meter).stream(self.messages)
        self.assertEqual(next(stream), "Hel")

        stream.close()

        # the usage chunk never arrived, so the call is estimated from the text that did: 100 prompt tokens, 3 characters
        self.assertEqual((self.meter.chat_calls, self.meter.prompt_tokens, self.meter.completion_tokens), (1, 100, 1))
        self.assertEqual(self.meter.estimated_calls, 1)

    def test_a_stream_the_server_closes_before_it_finished_is_an_error_but_is_still_charged(self):
        stream = ScriptedModelServer(self, drops_stream=True).llm(self.meter).stream(self.messages)

        # what arrived is shown, but is not taken for a whole answer
        self.assertEqual([next(stream), next(stream), next(stream)], ["Hel", "lo ", "there"])
        with pytest.raises(AgentLLMError, match="stopped before completing"):
            next(stream)

        self.assertEqual((self.meter.chat_calls, self.meter.completion_tokens, self.meter.estimated_calls), (1, 3, 1))

    def test_a_stream_the_server_refuses_costs_nothing(self):
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:9/v1", chat_model="chat-model"), meter=self.meter)

        with pytest.raises(AgentLLMUnavailableError):
            list(llm.stream(self.messages))

        self.assertEqual(self.meter.chat_calls, 0)

    def test_without_a_meter_nothing_extra_is_asked_of_the_server(self):
        server = ScriptedModelServer(self)

        list(server.llm(None).stream(self.messages))

        self.assertNotIn("stream_options", server.requests[0][1])

    def test_embeddings_count_the_reported_tokens_or_an_estimate(self):
        ScriptedModelServer(self, embedding_usage={"prompt_tokens": 7, "total_tokens": 7}).llm(self.meter).embed(["alpha", "beta"])
        self.assertEqual((self.meter.embedding_calls, self.meter.embedding_tokens, self.meter.estimated_calls), (1, 7, 0))
        self.assertEqual(self.meter.embedding_model, "embed-model")

        # zeros are no report: 40 + 40 characters
        estimated = UsageMeter(1, None, AgentUsage.INDEXING)
        zeros = {"prompt_tokens": 0, "total_tokens": 0}
        ScriptedModelServer(self, embedding_usage=zeros).llm(estimated).embed(["a" * 40, "b" * 40])
        self.assertEqual((estimated.embedding_tokens, estimated.estimated_calls), (20, 1))

    def test_the_built_in_keyword_vectors_cost_nothing(self):
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1", chat_model="chat-model"), meter=self.meter)

        llm.embed(["alpha", "beta"])

        self.assertEqual(self.meter.embedding_calls, 0)


class ThinkingModelTests(SimpleTestCase):
    """A model that thinks spends its token budget on the thinking; a reply with no answer is asked for again with more room"""

    def setUp(self):
        self.meter = UsageMeter(1, None, AgentUsage.INDEXING)
        self.messages = [{"role": "user", "content": "x" * 400}]
        # no database here, so no budget to look up (test_agent_budget has those)
        self.enterContext(mock.patch.object(UsageMeter, "budget_spent", return_value=False))

    def budgets(self, server):
        return [body["max_tokens"] for path, body in server.requests if path.endswith("/chat/completions")]

    def test_a_chat_reply_that_used_the_whole_budget_thinking_is_asked_for_again_with_more_room(self):
        server = ScriptedModelServer(self, thinks_up_to=500)

        reply = server.llm(self.meter).chat(self.messages, max_tokens=500)

        self.assertEqual(reply, "Hello there")
        self.assertEqual(self.budgets(server), [500, 2000])
        # both calls spent tokens, so both are charged
        self.assertEqual((self.meter.chat_calls, self.meter.prompt_tokens, self.meter.completion_tokens), (2, 240, 60))

    def test_a_streamed_reply_that_used_the_whole_budget_thinking_is_asked_for_again_with_more_room(self):
        server = ScriptedModelServer(self, thinks_up_to=500)

        pieces = list(server.llm(self.meter).stream(self.messages, max_tokens=500))

        self.assertEqual(pieces, ["Hel", "lo ", "there"])
        self.assertEqual(self.budgets(server), [500, 2000])
        self.assertEqual(self.meter.chat_calls, 2)

    def test_a_reply_that_fits_the_budget_is_asked_for_once(self):
        server = ScriptedModelServer(self, thinks_up_to=100)

        self.assertEqual(server.llm(None).chat(self.messages, max_tokens=500), "Hello there")
        self.assertEqual(list(server.llm(None).stream(self.messages, max_tokens=500)), ["Hel", "lo ", "there"])

        self.assertEqual(self.budgets(server), [500, 500])

    def test_the_second_attempt_is_the_last(self):
        server = ScriptedModelServer(self, thinks_up_to=10**6)

        self.assertEqual(server.llm(None).chat(self.messages, max_tokens=500), "")
        # a stream is an answer someone reads, so one with no text is an error, not a blank answer
        with self.assertRaisesMessage(AgentLLMError, "sent no answer"):
            list(server.llm(None).stream(self.messages, max_tokens=500))

        self.assertEqual(self.budgets(server), [500, 2000, 500, 2000])

    def test_an_answer_cut_off_by_the_budget_says_so_and_is_not_asked_for_again_nor_shown_twice(self):
        server = ScriptedModelServer(self, answer_ends="length")

        self.assertEqual(list(server.llm(None).stream(self.messages, max_tokens=500)), ["Hel", "lo ", "there", CUT_OFF_NOTE])
        # a chat reply is read by SEED, not shown, so it carries no note
        self.assertEqual(server.llm(None).chat(self.messages, max_tokens=500), "Hello there")

        self.assertEqual(self.budgets(server), [500, 500])


class ModelServerErrorTests(SimpleTestCase):
    """An HTTP error says what it can of its cause, in fixed sentences: the server's own text can echo the prompt"""

    SECRET = "the top secret passage of a building's audit"
    # What LM Studio answers when the prompt does not fit the context the model was loaded with
    CONTEXT_REPLY = (
        '{"error":"The number of tokens to keep from the initial prompt is greater than the context length. '
        'Try to load the model with a larger context length, or provide a shorter input"}'
    )

    def error_message(self, reply, call="chat"):
        llm = ScriptedModelServer(self, fails_with=(400, reply)).llm(None)
        messages = [{"role": "user", "content": "x"}]
        ask = llm.chat if call == "chat" else lambda messages: list(llm.stream(messages))
        with pytest.raises(AgentLLMError) as caught:
            ask(messages)
        return str(caught.value)

    def test_a_prompt_longer_than_the_context_window_is_named(self):
        for call in ("chat", "stream"):
            message = self.error_message(self.CONTEXT_REPLY, call)
            self.assertTrue(message.startswith("The model server returned HTTP 400. "), message)
            self.assertIn("larger context length", message)

    def test_a_model_that_is_not_loaded_is_named(self):
        for reply in ('{"error":"Model unloaded."}', '{"error":"Failed to load model \\"granite\\". Operation canceled."}'):
            self.assertIn("could not be loaded", self.error_message(reply), reply)

    def test_any_other_reply_shows_only_its_code(self):
        self.assertEqual(self.error_message('{"error":"Bad things happened"}'), "The model server returned HTTP 400.")
        self.assertEqual(self.error_message(""), "The model server returned HTTP 400.")

    def test_neither_the_message_nor_the_log_ever_carries_the_servers_text(self):
        for reply in (f'{{"error":"the prompt was: {self.SECRET}"}}', f'{{"error":"context length exceeded by: {self.SECRET}"}}'):
            with self.assertLogs("seed.agent.llm", level="WARNING") as logged:
                message = self.error_message(reply)

            self.assertNotIn(self.SECRET, message)
            self.assertNotIn(self.SECRET, "\n".join(logged.output))
        # the second one still named its cause, in the log as well
        self.assertIn("(context)", "\n".join(logged.output))


class BrokenReplyTests(SimpleTestCase):
    """A reply that stops, stalls or makes no sense after the server answered 200 is an error the agent can report"""

    MESSAGES = [{"role": "user", "content": "x"}]

    def llm(self, reply, *, timeout=5.0):
        """A client of a server that sends the raw `reply` to each request; it then closes the connection, or with no reply stalls"""
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        stalled = []

        def serve():
            while True:
                try:
                    connection, _ = listener.accept()
                except OSError:
                    return
                connection.recv(65536)
                connection.sendall(reply)
                if timeout < 1:
                    stalled.append(connection)  # held open, with nothing more sent
                else:
                    connection.close()

        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(lambda: [connection.close() for connection in stalled])
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        return AgentLLM(LLMConfig(base_url=url, chat_model="chat-model", embed_model="embed-model", timeout=timeout))

    @staticmethod
    def ok(body, length=None):
        return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (length or len(body), body)

    def assert_reported(self, call):
        with pytest.raises(AgentLLMError) as caught:
            call()
        self.assertNotIn("127.0.0.1", str(caught.value))
        self.assertNotIn("secret", str(caught.value))

    def test_a_reply_that_is_not_what_was_asked_for(self):
        for body in (b"<html>secret</html>", b'["secret"]', b'{"data": [{"name": "secret"}]}', b'{"data": "secret"}', b"\xff\xfe"):
            llm = self.llm(self.ok(body))
            with self.subTest(body=body):
                self.assert_reported(llm.list_models)
                self.assert_reported(lambda llm=llm: llm.embed(["boiler"]))
                self.assert_reported(lambda llm=llm: llm.chat(self.MESSAGES))
                self.assert_reported(lambda llm=llm: list(llm.stream(self.MESSAGES)))
                self.assertFalse(llm.status()["reachable"])

    def test_a_reply_with_values_of_the_wrong_kind(self):
        for content in (b'["secret"]', b"5", b'{"text": "secret"}'):
            chat = self.llm(self.ok(b'{"choices": [{"message": {"content": %s}}]}' % content))
            stream = self.llm(self.ok(b'data: {"choices": [{"delta": {"content": %s}, "finish_reason": "stop"}]}\n\n' % content))
            with self.subTest(content=content):
                self.assert_reported(lambda llm=chat: llm.chat(self.MESSAGES))
                self.assert_reported(lambda llm=stream: list(llm.stream(self.MESSAGES)))
        for embedding in (b"null", b"5", b"[]", b"[[1.0]]"):
            llm = self.llm(self.ok(b'{"data": [{"index": 0, "embedding": %s}]}' % embedding))
            with self.subTest(embedding=embedding):
                self.assert_reported(lambda llm=llm: llm.embed(["boiler"]))

    def test_a_stream_that_becomes_unreadable_after_some_text(self):
        start = b'data: {"choices": [{"delta": {"content": "Hel"}}]}\n\n'
        end = b'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'
        for broken in (b'{"choices": [{"delta": {"content": ["secret"]}}]}', b'{"choices": [{"delta": {"content": 0}}]}', b'{"choices": [{"secret'):
            pieces = []
            llm = self.llm(self.ok(start + b"data: " + broken + b"\n\n" + end))
            with self.subTest(broken=broken):
                with pytest.raises(AgentLLMError, match=UNREADABLE_REPLY):
                    for piece in llm.stream(self.MESSAGES):
                        pieces.append(piece)  # noqa: PERF402
                self.assertEqual(pieces, ["Hel"])

    def test_an_error_whose_explanation_breaks_off(self):
        reply = b"HTTP/1.1 500 Server Error\r\nTransfer-Encoding: chunked\r\n\r\nff\r\nsecret"
        self.assert_reported(lambda: self.llm(reply).chat(self.MESSAGES))
        self.assertFalse(self.llm(reply).status()["reachable"])

    def test_a_reply_that_is_not_http(self):
        self.assert_reported(self.llm(b"secret\r\n\r\n").list_models)

    def test_a_connection_that_closes_partway(self):
        body = b'data: {"choices": [{"delta": {"content": "Hel"}}]}\n\n'
        self.assert_reported(lambda: self.llm(self.ok(body, length=5000)).chat(self.MESSAGES))
        chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\nzz" % (len(body), body)
        self.assert_reported(lambda: list(self.llm(chunked).stream(self.MESSAGES)))

    def test_a_reply_that_stalls_past_the_time_limit(self):
        body = b'data: {"choices": [{"delta": {"content": "Hel"}}]}\n\n'
        llm = self.llm(self.ok(body, length=5000), timeout=0.2)
        self.assert_reported(lambda: llm.chat(self.MESSAGES))

        pieces = []
        self.assert_reported(lambda: [pieces.append(piece) for piece in llm.stream(self.MESSAGES)])
        self.assertEqual(pieces, ["Hel"])  # what came before is still shown


class UsageMeterTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("asker@demo.com", password="test_pass")
        self.org, _, _ = create_organization(self.user, "metered-org")

    def test_the_calls_of_one_question_are_recorded_as_one_row(self):
        meter = UsageMeter(self.org.id, self.user.id, AgentUsage.INVENTORY_QUESTION)
        meter.add_chat("chat-model", 100, 20)
        meter.add_chat("chat-model", 50, 10, estimated=True)
        meter.add_embedding("embed-model", 9)

        meter.record()

        usage = AgentUsage.objects.get()
        self.assertEqual((usage.organization_id, usage.user_id, usage.feature), (self.org.id, self.user.id, "inventory_question"))
        self.assertEqual((usage.chat_model, usage.chat_calls, usage.prompt_tokens, usage.completion_tokens), ("chat-model", 2, 150, 30))
        self.assertEqual((usage.embedding_model, usage.embedding_calls, usage.embedding_tokens), ("embed-model", 1, 9))
        self.assertEqual(usage.estimated_calls, 1)

    def test_no_calls_no_row_and_nothing_is_counted_twice(self):
        meter = UsageMeter(self.org.id, None, AgentUsage.ADVICE)
        meter.record()
        self.assertFalse(AgentUsage.objects.exists())

        meter.add_chat("chat-model", 10, 5)
        meter.record()
        meter.record()
        self.assertEqual(list(AgentUsage.objects.values_list("prompt_tokens", flat=True)), [10])

    def test_a_failure_to_record_never_breaks_an_answer(self):
        meter = UsageMeter(self.org.id, self.user.id, AgentUsage.ADVICE)
        meter.add_chat("chat-model", 10, 5)

        with (
            mock.patch("seed.agent.metering.AgentUsage.objects.create", side_effect=DatabaseError("down")),
            self.assertLogs("seed.agent.metering", "ERROR"),
        ):
            meter.record()

        self.assertEqual(meter.chat_calls, 0)

    def test_deleting_a_user_keeps_the_count_but_not_the_person(self):
        meter = UsageMeter(self.org.id, self.user.id, AgentUsage.ADVICE)
        meter.add_chat("chat-model", 10, 5)
        meter.record()

        self.user.delete()

        self.assertIsNone(AgentUsage.objects.get().user_id)

    def test_deleting_an_organization_deletes_its_usage(self):
        meter = UsageMeter(self.org.id, self.user.id, AgentUsage.ADVICE)
        meter.add_chat("chat-model", 10, 5)
        meter.record()

        self.org.delete()

        self.assertFalse(AgentUsage.objects.exists())


class MeteredFakeLLM(FakeLLM):
    """A scripted model that reports its tokens to the meter it is given, as the real client does"""

    meter: UsageMeter  # set by `attach`, as the real client is given its meter when it is made

    def attach(self, meter):
        self.meter = meter
        return self

    def chat(self, messages, *, temperature=0.0, max_tokens=600):
        reply = super().chat(messages, temperature=temperature, max_tokens=max_tokens)
        self.meter.add_chat("fake-model", 10, 4)
        return reply

    def stream(self, messages, *, temperature=0.2, max_tokens=2000):
        try:
            yield from super().stream(messages, temperature=temperature, max_tokens=max_tokens)
        finally:
            self.meter.add_chat("fake-model", 20, 6)

    def embed(self, texts, *, query=False):
        self.meter.add_embedding("fake-embedding", len(texts))
        return super().embed(texts, query=query)


def metered_model(llm):
    """What stands in for AgentLLM in the code under test: the scripted model, given the meter as the real client is"""

    def build(*_args, meter=None, **_kwargs):
        return llm.attach(meter)

    return build


@override_settings(SEED_AGENT_ENABLED=True)
class RecordingTests(AccessLevelBaseTestCase):
    """Every question is charged to the organization it is asked in and to the user who asked it"""

    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.org.root)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name="Root Tower", site_eui=150)
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=self.cycle, state=state)
        self.llm = MeteredFakeLLM(chat_replies=['{"question": "boiler?", "queries": ["boiler"]}'])
        for target in ("seed.agent.property_agent.AgentLLM", "seed.agent.org_agent.AgentLLM", "seed.agent.advisor.AgentLLM"):
            patcher = mock.patch(target, side_effect=metered_model(self.llm))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.login_as_root_member()

    def post(self, name, data, **kwargs):
        url = reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={self.org.id}"
        return self.client.post(url, data=json.dumps(data), content_type="application/json")

    def test_a_property_question_is_charged_to_the_asker_and_the_organization(self):
        read_events(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.view.id))

        usage = AgentUsage.objects.get()
        self.assertEqual(
            (usage.organization_id, usage.user_id, usage.feature), (self.org.id, self.root_member_user.id, "property_question")
        )
        # the question was rewritten (one chat call), answered (one streamed call), then followed by the questions to ask
        # next, which are sent unless the client turns them off (one chat call)
        self.assertEqual((usage.chat_calls, usage.prompt_tokens, usage.completion_tokens), (3, 40, 14))

    def test_a_property_question_without_suggestions_is_charged_two_calls(self):
        read_events(self.post("ask-property", {"question": "boiler?", "suggest": False}, property_view_id=self.view.id))

        usage = AgentUsage.objects.get()
        self.assertEqual((usage.chat_calls, usage.prompt_tokens, usage.completion_tokens), (2, 30, 10))

    def test_an_inventory_question_is_charged_the_same_way(self):
        eui = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="site_eui")
        self.llm.chat_replies = [json.dumps({"conditions": [{"field": f"site_eui_{eui.id}", "op": ">", "value": 100}]})]

        read_events(self.post("ask-inventory", {"question": "which have a high EUI?", "cycle_id": self.cycle.id}))

        usage = AgentUsage.objects.get()
        self.assertEqual(
            (usage.organization_id, usage.user_id, usage.feature), (self.org.id, self.root_member_user.id, "inventory_question")
        )
        self.assertGreater(usage.prompt_tokens, 0)

    def test_the_efficiency_measures_are_charged_too(self):
        read_events(self.post("advise-property", {}, property_view_id=self.view.id))

        usage = AgentUsage.objects.get()
        self.assertEqual((usage.user_id, usage.feature), (self.root_member_user.id, "advice"))
        self.assertGreater(usage.prompt_tokens, 0)

    def test_a_reader_that_leaves_is_still_charged(self):
        meter = UsageMeter(self.org.id, self.root_member_user.id, AgentUsage.PROPERTY_QUESTION)

        def events():
            meter.add_chat("fake-model", 20, 6)
            yield {"type": "token", "text": "An"}
            yield {"type": "token", "text": " answer"}

        stream = metered(meter, events())
        next(stream)
        stream.close()  # what closing the response does to the stream

        self.assertEqual(list(AgentUsage.objects.values_list("prompt_tokens", "completion_tokens")), [(20, 6)])

    def test_an_answer_that_fails_is_still_charged(self):
        meter = UsageMeter(self.org.id, self.root_member_user.id, AgentUsage.PROPERTY_QUESTION)

        def events():
            meter.add_chat("fake-model", 20, 0)
            raise RuntimeError("boom")
            yield {}

        with pytest.raises(RuntimeError):
            list(metered(meter, events()))

        self.assertEqual(AgentUsage.objects.get().prompt_tokens, 20)

    def test_a_question_that_is_refused_costs_nothing(self):
        self.assertEqual(self.post("ask-property", {"question": ""}, property_view_id=self.view.id).status_code, 400)
        self.assertEqual(self.post("ask-property", {"question": "boiler?"}, property_view_id=0).status_code, 404)
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertEqual(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.view.id).status_code, 404)

        self.assertFalse(AgentUsage.objects.exists())

    def test_another_organization_is_not_charged(self):
        other_user = User.objects.create_user("elsewhere@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "elsewhere-org")

        read_events(self.post("ask-property", {"question": "boiler?"}, property_view_id=self.view.id))

        self.assertFalse(AgentUsage.objects.filter(organization=other_org).exists())
        self.assertEqual(AgentUsage.objects.filter(organization=self.org).count(), 1)


@override_settings(SEED_AGENT_ENABLED=True)
class IndexingTests(TestCase):
    """Reading documents is charged to the organization, and to whoever added the source"""

    def setUp(self):
        self.user = User.objects.create_user("owner@demo.com", password="test_pass")
        self.org, _, _ = create_organization(self.user, "indexing-org")
        self.llm = MeteredFakeLLM()
        # index_source builds its model in knowledge, and the passages it reads are embedded by one that documents builds
        for target in ("seed.agent.knowledge.AgentLLM", "seed.agent.documents.AgentLLM"):
            patcher = mock.patch(target, side_effect=metered_model(self.llm))
            patcher.start()
            self.addCleanup(patcher.stop)

    def add(self, uploaded_by):
        from django.core.files.uploadedfile import SimpleUploadedFile

        source = AgentKnowledgeSource.objects.create(
            organization=self.org,
            name="Manual",
            kind=AgentKnowledgeSource.TRM,
            filename="manual.md",
            file=SimpleUploadedFile("manual.md", b"Boilers need tune ups. " * 50),
            uploaded_by=uploaded_by,
        )
        index_source(source)

    def test_reading_a_source_charges_its_uploader(self):
        self.add(self.user)

        usage = AgentUsage.objects.get()
        self.assertEqual((usage.organization_id, usage.user_id, usage.feature), (self.org.id, self.user.id, "indexing"))
        self.assertGreater(usage.embedding_tokens, 0)
        self.assertEqual(usage.chat_calls, 0)

    def test_a_source_nobody_added_is_the_organizations_alone(self):
        self.add(None)

        usage = AgentUsage.objects.get()
        self.assertEqual((usage.organization_id, usage.user_id), (self.org.id, None))


@override_settings(SEED_AGENT_ENABLED=True)
class TokenUsageTests(AccessLevelBaseTestCase):
    """The admin table: tokens by organization and by user, for superusers only"""

    def setUp(self):
        super().setUp()
        self.other_owner = User.objects.create_user("other_owner@demo.com", password="test_pass", first_name="Olive", last_name="Other")
        self.other_org, _, _ = create_organization(self.other_owner, "other-agent-org")
        self.quiet_org, _, _ = create_organization(self.other_owner, "quiet-agent-org")

    def spend(self, organization, user, *, feature=AgentUsage.PROPERTY_QUESTION, prompt=100, completion=20, embedding=0, estimated=0):
        return AgentUsage.objects.create(
            organization=organization,
            user=user,
            feature=feature,
            chat_calls=1,
            prompt_tokens=prompt,
            completion_tokens=completion,
            embedding_calls=int(bool(embedding)),
            embedding_tokens=embedding,
            estimated_calls=estimated,
        )

    def url(self, **query):
        suffix = "".join(f"?{key}={value}" for key, value in query.items())
        return reverse("api:v4:agent-knowledge-tokens") + suffix

    def seed_usage(self):
        self.spend(self.org, self.root_member_user, prompt=100, completion=20)
        self.spend(self.org, self.root_member_user, prompt=50, completion=10, estimated=1, feature=AgentUsage.ADVICE)
        self.spend(self.org, self.root_owner_user, prompt=10, completion=1)
        self.spend(self.org, None, feature=AgentUsage.INDEXING, prompt=0, completion=0, embedding=500)
        self.spend(self.other_org, self.other_owner, prompt=1000, completion=200)
        # the same person in two organizations is two rows
        self.spend(self.org, self.other_owner, prompt=7, completion=3)

    def test_only_superusers_see_it(self):
        self.seed_usage()

        for login in (self.login_as_root_owner, self.login_as_root_member, self.login_as_child_member):
            login()
            self.assertEqual(self.client.get(self.url()).status_code, 403, login.__name__)
        self.client.logout()
        self.assertIn(self.client.get(self.url()).status_code, (401, 403))
        self.client.login(**self.superuser_details)
        self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_nothing_is_there_when_the_server_has_agents_off(self):
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertEqual(self.client.get(self.url()).status_code, 404)

    def test_organizations_are_summed_with_the_biggest_spender_first(self):
        self.seed_usage()

        data = self.client.get(self.url()).json()

        self.assertEqual([row["name"] for row in data["organizations"][:2]], [self.other_org.name, self.org.name])
        ours = next(row for row in data["organizations"] if row["id"] == self.org.id)
        self.assertEqual((ours["requests"], ours["prompt_tokens"], ours["completion_tokens"], ours["embedding_tokens"]), (5, 167, 34, 500))
        self.assertEqual((ours["total_tokens"], ours["estimated_requests"], ours["users"]), (701, 1, 3))
        theirs = next(row for row in data["organizations"] if row["id"] == self.other_org.id)
        self.assertEqual((theirs["total_tokens"], theirs["requests"], theirs["users"]), (1200, 1, 1))

    def test_organizations_that_spent_nothing_are_listed_with_zeros(self):
        self.seed_usage()

        data = self.client.get(self.url()).json()

        quiet = next(row for row in data["organizations"] if row["id"] == self.quiet_org.id)
        self.assertEqual((quiet["requests"], quiet["total_tokens"], quiet["users"], quiet["last_used"]), (0, 0, 0, None))
        self.assertEqual({row["id"] for row in data["organizations"]}, set(self.org.__class__.objects.values_list("id", flat=True)))

    def test_users_are_summed_per_organization(self):
        self.seed_usage()

        data = self.client.get(self.url()).json()

        rows = {(row["organization_id"], row["email"]): row for row in data["users"]}
        member = rows[(self.org.id, self.root_member_user.email)]
        self.assertEqual(
            (member["requests"], member["prompt_tokens"], member["completion_tokens"], member["total_tokens"]), (2, 150, 30, 180)
        )
        self.assertEqual((member["organization_name"], member["estimated_requests"]), (self.org.name, 1))
        elsewhere = rows[(self.other_org.id, "other_owner@demo.com")]
        self.assertEqual((elsewhere["name"], elsewhere["total_tokens"]), ("Olive Other", 1200))
        self.assertEqual(rows[(self.org.id, "other_owner@demo.com")]["total_tokens"], 10)
        # work nobody started has a row of its own, without a person
        system = rows[(self.org.id, None)]
        self.assertEqual((system["user_id"], system["name"], system["embedding_tokens"]), (None, None, 500))
        totals = [row["total_tokens"] for row in data["users"]]
        self.assertEqual(totals, sorted(totals, reverse=True))

    def test_the_kinds_of_request_are_summed_and_the_totals_add_up(self):
        self.seed_usage()

        data = self.client.get(self.url()).json()

        features = {row["feature"]: row for row in data["features"]}
        self.assertEqual(features["advice"]["total_tokens"], 60)
        self.assertEqual((features["indexing"]["label"], features["indexing"]["total_tokens"]), ("Reading documents", 500))
        self.assertEqual(data["totals"]["total_tokens"], sum(row["total_tokens"] for row in data["organizations"]))
        self.assertEqual(data["totals"]["total_tokens"], sum(row["total_tokens"] for row in data["users"]))
        self.assertEqual(data["totals"]["requests"], 6)

    def test_a_period_leaves_out_older_use(self):
        old = self.spend(self.org, self.root_member_user, prompt=900, completion=100)
        AgentUsage.objects.filter(pk=old.pk).update(created=timezone.now() - timedelta(days=45))
        self.spend(self.org, self.root_member_user, prompt=5, completion=5)

        recent = self.client.get(self.url(days=30)).json()
        everything = self.client.get(self.url()).json()

        self.assertEqual((recent["totals"]["total_tokens"], recent["period"]["days"]), (10, 30))
        self.assertIsNotNone(recent["period"]["since"])
        self.assertEqual((everything["totals"]["total_tokens"], everything["period"]["days"]), (1010, None))

    def test_a_bad_period_is_refused(self):
        for days in ("0", "-3", "abc", "1.5", "99999"):
            with self.subTest(days=days):
                self.assertEqual(self.client.get(self.url(days=days)).status_code, 400)

    def test_a_deleted_user_stays_in_the_counts_without_a_name(self):
        self.spend(self.org, self.other_owner)
        self.other_owner.delete()

        data = self.client.get(self.url()).json()

        row = next(row for row in data["users"] if row["organization_id"] == self.org.id)
        self.assertEqual((row["user_id"], row["email"], row["total_tokens"]), (None, None, 120))

    def test_only_counts_and_people_are_in_it(self):
        self.seed_usage()
        read = token_usage()

        self.assertEqual({"period", "totals", "organizations", "users", "features"}, set(read))
        self.assertEqual(
            set(read["users"][0]),
            {
                "organization_id",
                "organization_name",
                "user_id",
                "email",
                "name",
                "requests",
                "prompt_tokens",
                "completion_tokens",
                "embedding_tokens",
                "estimated_requests",
                "last_used",
                "total_tokens",
            },
        )
