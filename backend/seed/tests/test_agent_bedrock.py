"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The SEED Agent on Amazon Bedrock, with a stand-in for the AWS client: no AWS account is needed
"""

import io
import json
import os
from dataclasses import replace
from unittest import mock

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from django.test import SimpleTestCase

from seed.agent import bedrock
from seed.agent.llm import AgentLLM, AgentLLMError, AgentLLMUnavailableError, LLMConfig
from seed.agent.metering import UsageMeter

HAIKU = "us.anthropic.claude-haiku-5-5"
TITAN = "amazon.titan-embed-text-v2:0"
QUESTION = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "secret boiler?"}]


class Events(list):
    closed = False

    def close(self):
        self.closed = True


def refused(code, message="secret boiler?"):
    return ClientError({"Error": {"Code": code, "Message": message}}, "Converse")


class BedrockTests(SimpleTestCase):
    def setUp(self):
        self.aws = mock.Mock()
        self.enterContext(mock.patch.object(bedrock, "_client", return_value=self.aws))
        # no database here, so no budget to look up (test_agent_budget has those)
        self.enterContext(mock.patch.object(UsageMeter, "budget_spent", return_value=False))
        self.meter = UsageMeter(1, None, "property_question")
        self.reply("Two boilers.")

    def llm(self, **changes):
        config = LLMConfig(base_url="bedrock://us-east-1", chat_model=HAIKU, embed_model=TITAN)
        return AgentLLM(replace(config, **changes), meter=self.meter)

    def reply(self, *texts, stop="end_turn"):
        self.aws.converse.return_value = {
            "output": {"message": {"content": [{"reasoningContent": {}}, *({"text": text} for text in texts)]}},
            "stopReason": stop,
            "usage": {"inputTokens": 120, "outputTokens": 90},
        }

    def events(self, *texts, stop="end_turn"):
        events = Events(
            [
                {"messageStart": {"role": "assistant"}},
                {"contentBlockDelta": {"delta": {"reasoningContent": {"text": "hm"}}}},
                *({"contentBlockDelta": {"delta": {"text": text}}} for text in texts),
                {"messageStop": {"stopReason": stop}},
                {"metadata": {"usage": {"inputTokens": 120, "outputTokens": 90}}},
            ]
        )
        self.aws.converse_stream.return_value = {"stream": events}
        return events

    def request(self):
        return self.aws.converse.call_args.kwargs

    def test_a_question_is_asked_without_temperature_and_with_room_to_think(self):
        self.assertEqual(self.llm(reasoning_effort="low").chat(QUESTION, max_tokens=300), "Two boilers.")
        self.assertEqual(
            self.request(),
            {
                "modelId": HAIKU,
                "system": [{"text": "Be brief."}],
                "messages": [{"role": "user", "content": [{"text": "secret boiler?"}]}],
                "inferenceConfig": {"maxTokens": 300 + bedrock.THINKING_TOKENS},
                "additionalModelRequestFields": {"output_config": {"effort": "low"}},
            },
        )
        self.assertEqual((self.meter.prompt_tokens, self.meter.completion_tokens, self.meter.estimated_calls), (120, 90, 0))

    def test_thinking_can_be_off_or_left_to_the_model(self):
        self.llm(reasoning_effort="none").chat(QUESTION, max_tokens=300)
        self.assertEqual(self.request()["inferenceConfig"], {"maxTokens": 300})
        self.assertEqual(self.request()["additionalModelRequestFields"], {"thinking": {"type": "disabled"}})
        self.llm().chat(QUESTION, max_tokens=300)
        self.assertNotIn("additionalModelRequestFields", self.request())

    def test_other_models_get_the_temperature_and_no_claude_settings(self):
        self.llm(chat_model="amazon.nova-lite-v1:0", reasoning_effort="low").chat(QUESTION, temperature=0.1, max_tokens=300)
        self.assertEqual(self.request()["inferenceConfig"], {"maxTokens": 300, "temperature": 0.1})
        self.assertNotIn("additionalModelRequestFields", self.request())

    def test_the_conversation_starts_with_the_user_and_takes_turns(self):
        turns = [("assistant", "Hi"), ("user", "one"), ("user", " "), ("user", "two"), ("assistant", "ok"), ("user", "three")]
        self.llm().chat([{"role": role, "content": text} for role, text in turns])
        self.assertEqual(
            [(message["role"], [part["text"] for part in message["content"]]) for message in self.request()["messages"]],
            [("user", ["one", "two"]), ("assistant", ["ok"]), ("user", ["three"])],
        )
        self.assertNotIn("system", self.request())

    def test_an_answer_streams_with_its_tokens_counted(self):
        events = self.events("Two ", "boilers.")
        self.assertEqual(list(self.llm().stream(QUESTION)), ["Two ", "boilers."])
        self.assertEqual((self.meter.prompt_tokens, self.meter.completion_tokens, self.meter.estimated_calls), (120, 90, 0))
        self.assertTrue(events.closed)

    def test_a_reader_that_stops_early_closes_the_stream(self):
        events = self.events("Two ", "boilers.")
        stream = self.llm().stream(QUESTION)
        next(stream)
        stream.close()
        self.assertTrue(events.closed)
        self.assertEqual(self.meter.estimated_calls, 1)

    def test_a_reply_that_only_thought_is_asked_for_again(self):
        self.reply(stop="max_tokens")
        self.llm().chat(QUESTION, max_tokens=300)
        limits = [call.kwargs["inferenceConfig"]["maxTokens"] for call in self.aws.converse.call_args_list]
        self.assertEqual(limits, [300 + bedrock.THINKING_TOKENS, 1200 + bedrock.THINKING_TOKENS])

    def test_a_refusal_is_not_an_empty_answer(self):
        self.reply(stop="refusal")
        self.assertEqual(self.llm().chat(QUESTION), bedrock.DECLINED)
        self.events(stop="refusal")
        self.assertEqual(list(self.llm().stream(QUESTION)), [bedrock.DECLINED])

    def test_errors_name_the_cause_and_never_repeat_the_prompt(self):
        cases = (
            (refused("AccessDeniedException"), AgentLLMError, "not allowed to use this model"),
            (refused("ThrottlingException"), AgentLLMError, "Too many requests"),
            (refused("ValidationException", "secret boiler? Input is too long"), AgentLLMError, "context window"),
            (refused("ValidationException", "The provided model identifier is invalid"), AgentLLMError, "SEED_AGENT_CHAT_MODEL"),
            (NoCredentialsError(), AgentLLMUnavailableError, "no AWS credentials"),
            (EndpointConnectionError(endpoint_url="https://x"), AgentLLMUnavailableError, "Cannot reach Amazon Bedrock"),
        )
        for error, kind, words in cases:
            with self.subTest(words), self.assertLogs("seed.agent.bedrock", "WARNING") as logs:
                self.aws.converse.side_effect = error
                with pytest.raises(kind, match=words) as raised:
                    self.llm().chat(QUESTION)
                self.assertNotIn("secret", str(raised.value) + "".join(logs.output))
                self.assertIsNone(raised.value.__cause__)

    def test_a_stream_that_breaks_is_an_agent_error(self):
        def broken():
            yield {"contentBlockDelta": {"delta": {"text": "Two "}}}
            raise refused("ModelStreamErrorException")

        stream = mock.MagicMock()
        stream.__iter__.side_effect = broken
        self.aws.converse_stream.return_value = {"stream": stream}
        with pytest.raises(AgentLLMError, match="ModelStreamErrorException"):
            list(self.llm().stream(QUESTION))
        stream.close.assert_called_once()

    def test_texts_are_embedded_in_order_and_counted(self):
        def invoke_model(modelId, body):  # noqa: N803
            text = json.loads(body)["inputText"]
            return {"body": io.BytesIO(json.dumps({"embedding": [len(text), 0], "inputTextTokenCount": len(text)}).encode())}

        self.aws.invoke_model.side_effect = invoke_model
        llm = self.llm()
        with mock.patch.object(llm._bedrock, "_embed", wraps=llm._bedrock._embed) as embed:
            self.assertEqual(llm.embed(["a", "bbb", "cc"]).tolist(), [[1, 0]] * 3)
            self.assertEqual(
                [row["embedding"][0] for row in embed(self.aws, {"model": TITAN, "input": ["a", "bbb", "cc"]})["data"]], [1, 3, 2]
            )
        self.assertEqual(self.meter.embedding_tokens, 6)

    def test_other_embedding_models_are_refused(self):
        with pytest.raises(AgentLLMError, match="SEED_AGENT_EMBED_MODEL"):
            self.llm(embed_model="text-embedding-nomic-embed-text-v1.5").embed(["text"])

    def test_the_status_lists_the_configured_models_and_is_remote(self):
        llm = self.llm()
        self.assertFalse(llm.is_local)
        self.assertEqual(llm.list_models(), [HAIKU, TITAN])
        self.assertEqual(self.aws.mock_calls, [])
        self.assertIn("no chat model", self.llm(chat_model="").status()["error"])

    def test_the_url_must_name_a_region(self):
        for url in ("bedrock://", "bedrock://example.com", "bedrock://us-east-1/x", "bedrock://user:pw@us-east-1"):
            with self.subTest(url):
                with pytest.raises(AgentLLMError, match="AWS region") as raised:
                    self.llm(base_url=url)
                self.assertNotIn("pw", str(raised.value))


class BedrockCredentialTests(SimpleTestCase):
    KEYS = {"AWS_ACCESS_KEY_ID": "email-key", "AWS_SECRET_ACCESS_KEY": "x"}

    def key_in_use(self, **env):
        bedrock._client.cache_clear()
        self.addCleanup(bedrock._client.cache_clear)
        # not the AWS settings of whoever runs the tests, such as AWS_PROFILE
        others = {name: value for name, value in os.environ.items() if not name.startswith("AWS_")}
        no_files = {"AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull}
        with (
            mock.patch.dict(os.environ, {**others, **self.KEYS, **env, **no_files}, clear=True),
            mock.patch("botocore.credentials.AssumeRoleWithWebIdentityProvider.load", return_value=None),
            mock.patch("botocore.credentials.ContainerProvider.load", return_value=None),
            mock.patch("botocore.credentials.InstanceMetadataProvider.load", return_value=None),
        ):
            credentials = bedrock._client("us-east-1", 5.0)._request_signer._credentials
            return credentials and credentials.access_key

    def test_keys_in_the_environment_are_used_unless_the_pod_has_a_role(self):
        self.assertEqual(self.key_in_use(), "email-key")
        self.assertIsNone(self.key_in_use(AWS_WEB_IDENTITY_TOKEN_FILE="/token"))
        self.assertIsNone(self.key_in_use(AWS_CONTAINER_CREDENTIALS_FULL_URI="http://169.254.170.23/v1/credentials"))
