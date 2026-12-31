"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Client for an OpenAI-compatible model server, and the one place that decides where SEED text may go (`host_policy`): this
computer, a listed private http host, or a listed https host. Proxy settings are ignored.
"""

import hashlib
import http.client
import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.request
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

import numpy as np
from django.conf import settings

from seed.agent.metering import UsageMeter, estimate_tokens, reported_tokens

logger = logging.getLogger(__name__)

# Models trained with task prefixes need them for good retrieval; others get the text unchanged
EMBEDDING_PREFIXES = {"nomic": ("search_document: ", "search_query: ")}
# Markers some thinking models read to keep their thinking short (LM Studio ignores `reasoning_effort` for them)
LOW_EFFORT_MARKERS = {"granite-4.2": "{reasoning effort: low}"}
# HTTP errors recognized by their wording, shown as these fixed sentences (the server's own text can echo the prompt)
KNOWN_SERVER_ERRORS = (
    (
        "context",
        ("context length", "context window", "tokens to keep", "maximum context"),
        "The question is longer than the model's context window. Load the model with a larger context length.",
    ),
    (
        "model",
        ("model unloaded", "failed to load", "not loaded", "insufficient system resources", "out of memory"),
        "The model is not loaded or could not be loaded. Load it in the model server, and free memory if it is short.",
    ),
)
# A reply that spent its whole token budget thinking is asked for again with this many times the budget
THINKING_RETRY_FACTOR = 4
HASHED_EMBEDDING_DIMENSIONS = 512
# Ends an answer that the token limit stopped partway, which would otherwise read as a finished one
CUT_OFF_NOTE = "\n\n*This answer was cut off because it reached its length limit.*"
UNREADABLE_REPLY = "The model server sent a reply SEED could not read."
# What reading a reply can raise after the connection is made: a time-out or a dropped connection, or a broken HTTP reply
READ_ERRORS = (OSError, ValueError, http.client.HTTPException)
_TOKEN = re.compile(r"[a-z0-9]+")


class AgentLLMError(RuntimeError):
    """The model server returned an error, or this server may not send it text."""


class AgentLLMUnavailableError(AgentLLMError):
    """The model server could not be reached at all."""


class AgentBudgetExceededError(AgentLLMError):
    """The organization has spent its monthly token budget."""


class LanguageModel(Protocol):
    """What the agent needs of a model server (AgentLLM, or a stand-in in tests)"""

    @property
    def has_semantic_search(self) -> bool: ...

    @property
    def embedding_id(self) -> str: ...

    def chat_model(self) -> str: ...

    def embed(self, texts: Sequence[str], *, query: bool = False) -> np.ndarray: ...

    def chat(self, messages: list[dict], *, temperature: float = 0.0, max_tokens: int = 600) -> str: ...

    def stream(self, messages: list[dict], *, temperature: float = 0.2, max_tokens: int = 2000) -> Generator[str]: ...


def host_policy(url: str, allowed_hosts: Sequence[str] = (), http_hosts: Sequence[str] = ()) -> bool:
    """
    Whether the model server at `url` is on this computer or a private host the administrator listed in `http_hosts`
    (True: local), or an allowed remote host (False). Raises AgentLLMError for any other host, for an allowed remote host
    without https, and for a listed private host that resolves to a public address. The URL itself is the administrator's
    (an environment variable), so the address is checked when the agent starts a request, not pinned for it.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise AgentLLMError("The model server's URL is not a valid http(s) URL.")
    hostname = parsed.hostname.lower()
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(hostname, parsed.port or 80)}
    except socket.gaierror as exc:
        raise AgentLLMError("Cannot resolve the model server's host name.") from exc
    ips = [ipaddress.ip_address(str(address).split("%")[0]) for address in addresses]
    if ips and all(ip.is_loopback for ip in ips):
        return True
    if hostname in {host.lower() for host in http_hosts}:
        # e.g., a Docker service (http://ollama:11434) or host.docker.internal: plain http, on a private network only
        if not ips or not all(ip.is_private for ip in ips):
            raise AgentLLMError("Refusing to send SEED data over http to a model server that is not on a private network.")
        return True
    if hostname not in {host.lower() for host in allowed_hosts}:
        raise AgentLLMError(
            "Refusing to send SEED data to the configured model server: it must run on this computer, or its host "
            "must be listed in SEED_AGENT_ALLOWED_HOSTS."
        )
    if parsed.scheme != "https":
        raise AgentLLMError("Refusing to send SEED data to the configured model server without https.")
    return False


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A model server that redirects is an error: following it would send the prompt and the API key somewhere else"""

    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    chat_model: str = ""  # empty: the first non-embedding model the server lists
    embed_model: str = ""  # empty: no semantic search (keyword search only)
    api_key: str = ""
    allowed_hosts: tuple[str, ...] = ()
    http_hosts: tuple[str, ...] = ()  # private hosts reached over plain http, treated as local
    timeout: float = 300.0
    # empty: not sent. "none" turns off the hidden thinking of reasoning models such as gemma-4-e4b. Models that read a low-effort
    # marker (LOW_EFFORT_MARKERS) get it unless this is "medium" or "high"
    reasoning_effort: str = ""

    @classmethod
    def from_settings(cls) -> "LLMConfig":
        return cls(
            base_url=settings.SEED_AGENT_LLM_URL,
            chat_model=settings.SEED_AGENT_CHAT_MODEL,
            embed_model=settings.SEED_AGENT_EMBED_MODEL,
            api_key=settings.SEED_AGENT_API_KEY,
            allowed_hosts=tuple(settings.SEED_AGENT_ALLOWED_HOSTS),
            http_hosts=tuple(settings.SEED_AGENT_ALLOW_HTTP_HOSTS),
            timeout=float(settings.SEED_AGENT_TIMEOUT_SECONDS),
            reasoning_effort=settings.SEED_AGENT_REASONING_EFFORT,
        )


class AgentLLM:
    def __init__(self, config: LLMConfig | None = None, meter: UsageMeter | None = None):
        self.config = config or LLMConfig.from_settings()
        self.meter = meter  # when given, the tokens of every call are added to it
        self.base_url = self.config.base_url.rstrip("/")
        self.is_local = host_policy(self.base_url, self.config.allowed_hosts, self.config.http_hosts)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)
        self._chat_model = self.config.chat_model

    def _open(self, path: str, payload: dict | None = None, *, timeout: float | None = None):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers)  # noqa: S310 (http(s) checked above)
        try:
            return self._opener.open(request, timeout=timeout or self.config.timeout)
        except urllib.error.HTTPError as exc:
            # The body can echo the prompt, so only the status code and a known cause are kept, for the log and for the user
            label, hint = self._known_server_error(exc)
            logger.warning("SEED Agent: the model server returned HTTP %s for %s%s", exc.code, path, f" ({label})" if label else "")
            raise AgentLLMError(f"The model server returned HTTP {exc.code}. {hint}".strip()) from exc
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            logger.warning("SEED Agent: cannot reach the model server (%s)", type(exc).__name__)
            raise AgentLLMUnavailableError("Cannot reach the model server.") from exc

    @staticmethod
    def _known_server_error(error: urllib.error.HTTPError) -> tuple[str, str]:
        """(label, sentence for the user) of a cause the server's reply names, or two empty strings"""
        try:
            reply = error.read(4096).decode("utf-8", "replace").lower()
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            return "", ""
        for label, wordings, hint in KNOWN_SERVER_ERRORS:
            if any(wording in reply for wording in wordings):
                return label, hint
        return "", ""

    def _json(self, path: str, payload: dict | None = None, *, timeout: float | None = None) -> dict:
        with self._open(path, payload, timeout=timeout) as response:
            try:
                body = response.read()
            except READ_ERRORS as exc:
                raise self._interrupted(exc) from exc
        try:
            reply = json.loads(body)
        except ValueError as exc:
            raise AgentLLMError(UNREADABLE_REPLY) from exc
        if not isinstance(reply, dict):
            raise AgentLLMError(UNREADABLE_REPLY)
        return reply

    @staticmethod
    def _interrupted(exc: Exception) -> AgentLLMError:
        logger.warning("SEED Agent: the model server's reply was interrupted (%s)", type(exc).__name__)
        return AgentLLMError("The model server stopped before completing its answer. Try again.")

    def list_models(self, *, timeout: float | None = None) -> list[str]:
        try:
            return [str(model["id"]) for model in self._json("/models", timeout=timeout).get("data", [])]
        except (KeyError, TypeError) as exc:
            raise AgentLLMError(UNREADABLE_REPLY) from exc

    def chat_model(self) -> str:
        if self._chat_model:
            return self._chat_model
        candidates = [model for model in self.list_models() if "embed" not in model.lower()]
        if not candidates:
            raise AgentLLMError("The model server lists no chat model. Load one, or set SEED_AGENT_CHAT_MODEL.")
        self._chat_model = candidates[0]
        return self._chat_model

    @property
    def embedding_id(self) -> str:
        """Names the vector space of `embed`: vectors with different ids are never compared"""
        if self.config.embed_model:
            return f"{self.config.embed_model}:{'local' if self.is_local else self.base_url}"
        return f"hashed:{HASHED_EMBEDDING_DIMENSIONS}"

    @property
    def has_semantic_search(self) -> bool:
        return bool(self.config.embed_model)

    def _prefix(self, query: bool) -> str:
        model = self.config.embed_model.lower()
        return next((prefixes[1 if query else 0] for name, prefixes in EMBEDDING_PREFIXES.items() if name in model), "")

    def embed(self, texts: Sequence[str], *, query: bool = False) -> np.ndarray:
        """Unit-length float32 vectors for the texts, one row each"""
        if not self.config.embed_model:
            return hashed_embeddings(texts)
        self._check_budget()
        prefix = self._prefix(query)
        inputs = [prefix + text for text in texts]
        reply = self._json("/embeddings", {"model": self.config.embed_model, "input": inputs})
        try:
            rows = sorted(reply.get("data", []), key=lambda row: row.get("index", 0))
            vectors = np.array([row["embedding"] for row in rows], dtype=np.float32)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise AgentLLMError(UNREADABLE_REPLY) from exc
        if len(rows) != len(texts):
            raise AgentLLMError(f"Embedding server returned {len(rows)} vectors for {len(texts)} inputs")
        if vectors.ndim != 2 or not vectors.shape[1]:
            raise AgentLLMError(UNREADABLE_REPLY)
        if self.meter is not None:
            counts = reported_tokens(reply.get("usage"))
            tokens = sum(counts) if counts else estimate_tokens(sum(len(text) for text in inputs))
            self.meter.add_embedding(self.config.embed_model, tokens, estimated=counts is None)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vectors / norms

    def _check_budget(self) -> None:
        """Raises AgentBudgetExceededError before a call the organization's monthly budget has no room for"""
        if self.meter is not None and self.meter.budget_spent():
            raise AgentBudgetExceededError(
                "The organization has used its SEED Agent token budget for this month. A SEED administrator can raise it."
            )

    def _with_low_effort(self, messages: list[dict]) -> list[dict]:
        """The messages, with the marker that keeps a thinking model's hidden reasoning short on the last question, for models that read one"""
        model = self.chat_model().lower()
        marker = next((marker for name, marker in LOW_EFFORT_MARKERS.items() if name in model), "")
        last_user = next((index for index in range(len(messages) - 1, -1, -1) if messages[index].get("role") == "user"), None)
        if not marker or last_user is None or self.config.reasoning_effort in {"medium", "high"}:
            return messages
        question = {**messages[last_user], "content": f"{messages[last_user].get('content') or ''}\n\n{marker}"}
        return [*messages[:last_user], question, *messages[last_user + 1 :]]

    def _chat_payload(self, messages: list[dict], temperature: float, max_tokens: int, stream: bool) -> dict:
        payload = {
            "model": self.chat_model(),
            "messages": self._with_low_effort(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if self.config.reasoning_effort:
            payload["reasoning_effort"] = self.config.reasoning_effort
        return payload

    def _meter_chat(self, messages: list[dict], reply_characters: int, usage: object) -> None:
        """Add a chat call to the meter: the tokens the server reported, else an estimate from the text's length"""
        if self.meter is None:
            return
        counts = reported_tokens(usage)
        estimated = counts is None
        if counts is None:
            prompt_characters = sum(len(str(message.get("content") or "")) for message in messages)
            counts = (estimate_tokens(prompt_characters), estimate_tokens(reply_characters))
        self.meter.add_chat(self.chat_model(), *counts, estimated=estimated)

    def _chat_once(self, messages: list[dict], temperature: float, max_tokens: int) -> tuple[str, str]:
        """The reply's text and why the server stopped"""
        self._check_budget()
        reply = self._json("/chat/completions", self._chat_payload(messages, temperature, max_tokens, False))
        try:
            choice = reply["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise AgentLLMError(UNREADABLE_REPLY) from exc
        if not isinstance(text, str):
            raise AgentLLMError(UNREADABLE_REPLY)
        self._meter_chat(messages, len(text), reply.get("usage"))
        return text, choice.get("finish_reason") or ""

    def chat(self, messages: list[dict], *, temperature: float = 0.0, max_tokens: int = 600) -> str:
        text, finish_reason = self._chat_once(messages, temperature, max_tokens)
        if not text.strip() and finish_reason == "length":
            # A thinking model used the whole budget before it began to answer
            text, _ = self._chat_once(messages, temperature, max_tokens * THINKING_RETRY_FACTOR)
        return text

    def stream(self, messages: list[dict], *, temperature: float = 0.2, max_tokens: int = 2000) -> Generator[str]:
        """
        Yield the reply text piece by piece, with a note at its end if the token limit cut it off; closing the generator closes
        the HTTP stream. Raises AgentLLMError for a reply with no text.
        """
        finish_reason, answered = yield from self._stream_once(messages, temperature, max_tokens)
        if finish_reason == "length" and not answered:
            # A thinking model used the whole budget before it began to answer (nothing has been shown yet)
            finish_reason, answered = yield from self._stream_once(messages, temperature, max_tokens * THINKING_RETRY_FACTOR)
        if not answered:
            raise AgentLLMError("The model sent no answer. Try again.")
        if finish_reason == "length":
            yield CUT_OFF_NOTE

    def _stream_once(self, messages: list[dict], temperature: float, max_tokens: int) -> Generator[str, None, tuple[str, bool]]:
        """Yield the reply text piece by piece, then return why the server stopped and whether it sent any text"""
        self._check_budget()
        payload = self._chat_payload(messages, temperature, max_tokens, True)
        if self.meter is not None:
            payload["stream_options"] = {"include_usage": True}  # the final chunk then reports the tokens used
        usage, finish_reason, reply_characters, answered = None, "", 0, False
        with self._open("/chat/completions", payload) as response:
            try:
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if body == "[DONE]":
                        break
                    if not body:
                        continue
                    try:
                        chunk = json.loads(body)
                    except ValueError as exc:
                        raise AgentLLMError(UNREADABLE_REPLY) from exc
                    try:
                        usage = chunk.get("usage") or usage
                        choice = chunk["choices"][0]
                        finish_reason = choice.get("finish_reason") or finish_reason
                        delta = choice.get("delta", {}).get("content")
                    except (KeyError, IndexError, TypeError, AttributeError):
                        continue
                    if delta is not None and not isinstance(delta, str):
                        raise AgentLLMError(UNREADABLE_REPLY)
                    if delta:
                        reply_characters += len(delta)
                        answered = answered or bool(delta.strip())
                        yield delta
                else:
                    if not finish_reason:
                        raise AgentLLMError("The model server stopped before completing its answer. Try again.")
                return finish_reason, answered
            except READ_ERRORS as exc:
                raise self._interrupted(exc) from exc
            finally:
                # Also when the reader stops early: the server has spent tokens on what it generated
                self._meter_chat(messages, reply_characters, usage)

    def status(self) -> dict:
        """What the model server offers, without raising when it is down"""
        try:
            models = self.list_models(timeout=3)
        except AgentLLMError as exc:
            return {"reachable": False, "chat_model": None, "embedding_model": None, "semantic_search": False, "error": str(exc)}
        chat_models = [model for model in models if "embed" not in model.lower()]
        chat_model = self.config.chat_model or (chat_models[0] if chat_models else None)
        return {
            "reachable": True,
            "chat_model": chat_model,
            "embedding_model": self.config.embed_model or None,
            "semantic_search": self.has_semantic_search,
            "error": None if chat_model else "The model server lists no chat model.",
        }


def hashed_embeddings(texts: Sequence[str], dimensions: int = HASHED_EMBEDDING_DIMENSIONS) -> np.ndarray:
    """Deterministic hashed bag-of-words vectors (unit length): the fallback when no embedding model is configured, and for tests"""
    vectors = np.zeros((len(texts), dimensions), dtype=np.float32)
    for row, text in enumerate(texts):
        for token in _TOKEN.findall(text.lower()):
            vectors[row, int(hashlib.md5(token.encode(), usedforsecurity=False).hexdigest(), 16) % dimensions] += 1.0
        norm = np.linalg.norm(vectors[row])
        if norm:
            vectors[row] /= norm
    return vectors
