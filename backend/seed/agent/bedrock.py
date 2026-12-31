"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Amazon Bedrock as the agent's model server (SEED_AGENT_LLM_URL=bedrock://<region>). It takes the OpenAI-style requests that
AgentLLM sends and gives back OpenAI-style replies, so counting tokens, budgets and reading replies work as for any server.
"""

import functools
import json
import logging
import os
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import boto3
import botocore.session
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from urllib3.exceptions import HTTPError

from seed.agent.llm import AgentLLMError, AgentLLMUnavailableError, LLMConfig

logger = logging.getLogger(__name__)

_REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")
# Claude thinks before it answers, and Bedrock counts that toward the reply's token limit. The agent's limits are for the answer
# alone, so this much is added for the thinking (long reports used up to 31,000 tokens at medium effort)
THINKING_TOKENS = 32_000
EMBEDDING_THREADS = 8  # Titan embeds one text per request
FINISH_REASONS = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length", "model_context_window_exceeded": "length"}
DECLINED = "The model declined to answer this."
HINTS = {
    "AccessDeniedException": "SEED's AWS identity is not allowed to use this model.",
    "ExpiredTokenException": "SEED's AWS credentials have expired.",
    "ModelNotReadyException": "The model is not ready. Try again.",
    "ResourceNotFoundException": "The model does not exist in this region.",
    "ServiceUnavailableException": "Bedrock is busy. Try again.",
    "ThrottlingException": "Too many requests at once. Try again in a minute.",
    "UnrecognizedClientException": "SEED's AWS credentials are not valid.",
}
# Causes of a ValidationException, by words in Bedrock's message
VALIDATION_HINTS = {
    "too long": "The question is longer than the model's context window.",
    "model identifier": "Check SEED_AGENT_CHAT_MODEL and SEED_AGENT_EMBED_MODEL.",
}


@functools.lru_cache(maxsize=4)
def _client(region: str, timeout: float):
    session = botocore.session.get_session()
    if os.environ.get("AWS_WEB_IDENTITY_TOKEN_FILE") or os.environ.get("AWS_CONTAINER_CREDENTIALS_FULL_URI"):
        # A Kubernetes pod with its own role: use that, not the keys in the environment, which SEED has for sending email
        session.get_component("credential_provider").remove("env")
    # A request that times out is sent, and billed, again: at most once
    config = Config(read_timeout=timeout, connect_timeout=10, retries={"mode": "standard", "total_max_attempts": 2})
    return boto3.Session(botocore_session=session).client("bedrock-runtime", region_name=region, config=config)


def _failure(exc: Exception) -> AgentLLMError:
    """
    What to tell the user. Bedrock's own message can repeat the prompt, so only its error code is shown and
    logged, and the original error is not chained.
    """
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {})
        code = error.get("Code", "")
        logger.warning("SEED Agent: Amazon Bedrock returned %s", code)
        message = error.get("Message", "").lower()
        hint = HINTS.get(code) or next((hint for words, hint in VALIDATION_HINTS.items() if words in message), "")
        return AgentLLMError(f"Amazon Bedrock returned {code}. {hint}".strip())
    logger.warning("SEED Agent: cannot reach Amazon Bedrock (%s)", type(exc).__name__)
    if isinstance(exc, NoCredentialsError):
        return AgentLLMUnavailableError("SEED has no AWS credentials for Amazon Bedrock.")
    return AgentLLMUnavailableError("Cannot reach Amazon Bedrock.")


class _Reply:
    """What AgentLLM reads of an HTTP response: the whole body, or its lines as they arrive"""

    def __init__(self, body: dict | None = None, lines: Iterator[bytes] | None = None, close=lambda: None):
        self._body, self._lines, self._close = body, lines, close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._close()

    def __iter__(self):
        return self._lines or iter(())

    def read(self) -> bytes:
        return json.dumps(self._body).encode()


class BedrockServer:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.region = config.base_url.removeprefix("bedrock://").strip("/")
        if not _REGION.fullmatch(self.region):
            raise AgentLLMError("SEED_AGENT_LLM_URL must name an AWS region, such as bedrock://us-east-1.")

    def open(self, path: str, payload: dict | None = None) -> _Reply:
        if path == "/models" or payload is None:
            # Only the configured models: listing Bedrock's would need another permission
            return _Reply({"data": [{"id": model} for model in (self.config.chat_model, self.config.embed_model) if model]})
        try:
            client = _client(self.region, self.config.timeout)
            if path == "/embeddings":
                return _Reply(self._embed(client, payload))
            request = self._converse_request(payload)
            if payload["stream"]:
                stream = client.converse_stream(**request)["stream"]
                return _Reply(lines=self._lines(stream), close=stream.close)
            reply = client.converse(**request)
        except (BotoCoreError, ClientError, HTTPError) as exc:
            raise _failure(exc) from None
        text = "".join(block.get("text", "") for block in reply["output"]["message"]["content"])
        finish_reason = FINISH_REASONS.get(reply["stopReason"])
        choice = {"message": {"content": text if finish_reason else text or DECLINED}, "finish_reason": finish_reason or "content_filter"}
        return _Reply({"choices": [choice], "usage": self._usage(reply["usage"])})

    def _converse_request(self, payload: dict) -> dict:
        system, messages = [], []
        for message in payload["messages"]:
            content = {"text": message["content"]}
            if not message["content"].strip():
                continue  # refused by Bedrock
            if message["role"] == "system":
                system.append(content)
            elif messages and messages[-1]["role"] == message["role"]:
                messages[-1]["content"].append(content)  # the roles must take turns
            elif messages or message["role"] == "user":  # and the user goes first
                messages.append({"role": message["role"], "content": [content]})
        request = {"modelId": payload["model"], "messages": messages, "inferenceConfig": {"maxTokens": payload["max_tokens"]}}
        if system:
            request["system"] = system
        if "anthropic." not in payload["model"]:
            request["inferenceConfig"]["temperature"] = payload["temperature"]
        elif self.config.reasoning_effort == "none":
            request["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
        else:
            # Claude refuses `temperature`
            request["inferenceConfig"]["maxTokens"] += THINKING_TOKENS
            if self.config.reasoning_effort:
                request["additionalModelRequestFields"] = {"output_config": {"effort": self.config.reasoning_effort}}
        return request

    @staticmethod
    def _usage(usage: dict) -> dict:
        return {"prompt_tokens": usage["inputTokens"], "completion_tokens": usage["outputTokens"]}  # thinking is in the output

    def _lines(self, stream) -> Iterator[bytes]:
        """Bedrock's events as the lines of an OpenAI-style stream"""
        answered = False
        try:
            for event in stream:
                chunk: dict = {}
                if text := event.get("contentBlockDelta", {}).get("delta", {}).get("text"):
                    answered = True
                    chunk = {"choices": [{"delta": {"content": text}}]}
                elif "messageStop" in event:
                    finish_reason = FINISH_REASONS.get(event["messageStop"]["stopReason"])
                    delta = {} if finish_reason or answered else {"content": DECLINED}
                    chunk = {"choices": [{"delta": delta, "finish_reason": finish_reason or "content_filter"}]}
                elif "metadata" in event:
                    chunk = {"choices": [], "usage": self._usage(event["metadata"]["usage"])}
                if chunk:
                    yield b"data: " + json.dumps(chunk).encode()
        except (BotoCoreError, ClientError, HTTPError) as exc:
            raise _failure(exc) from None
        yield b"data: [DONE]"

    def _embed(self, client, payload: dict) -> dict:
        if "titan-embed-text" not in payload["model"]:
            raise AgentLLMError("With Amazon Bedrock, SEED_AGENT_EMBED_MODEL must be an Amazon Titan text embedding model, or empty.")

        def embed(text: str) -> dict:
            return json.loads(client.invoke_model(modelId=payload["model"], body=json.dumps({"inputText": text}))["body"].read())

        with ThreadPoolExecutor(EMBEDDING_THREADS) as pool:
            replies = list(pool.map(embed, payload["input"]))
        return {
            "data": [{"index": index, "embedding": reply["embedding"]} for index, reply in enumerate(replies)],
            "usage": {"prompt_tokens": sum(reply["inputTextTokenCount"] for reply in replies)},
        }
