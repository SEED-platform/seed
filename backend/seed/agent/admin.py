"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What superusers see of the SEED Agent's server setup. The settings are environment variables, shown here but changed only
there: the model server's address, key and allowed hosts decide where SEED data goes.
"""

import time
from collections.abc import Callable
from urllib.parse import urlparse, urlunparse

from django.conf import settings
from django.db.models import Count, Q
from rest_framework.settings import api_settings

from seed.agent.llm import AgentLLM, AgentLLMError
from seed.models import AgentKnowledgeChunk, BuildingFileChunk, InventoryDocumentChunk

TEST_TEXT = "SEED connection test"


def _without_credentials(url: str) -> str:
    parsed = urlparse(url)
    if not (parsed.username or parsed.password):
        return url
    host = (parsed.hostname or "") + (f":{parsed.port}" if parsed.port else "")
    return urlunparse(parsed._replace(netloc=host))


def settings_shown() -> list[dict]:
    """Every SEED_AGENT_* setting's value, with the API key shown only as set or not"""
    rows = [
        ("SEED_AGENT_ENABLED", settings.SEED_AGENT_ENABLED),
        ("SEED_AGENT_LLM_URL", _without_credentials(settings.SEED_AGENT_LLM_URL)),
        ("SEED_AGENT_CHAT_MODEL", settings.SEED_AGENT_CHAT_MODEL),
        ("SEED_AGENT_EMBED_MODEL", settings.SEED_AGENT_EMBED_MODEL),
        ("SEED_AGENT_API_KEY", "set" if settings.SEED_AGENT_API_KEY else "not set"),
        ("SEED_AGENT_ALLOWED_HOSTS", ", ".join(settings.SEED_AGENT_ALLOWED_HOSTS)),
        ("SEED_AGENT_ALLOW_HTTP_HOSTS", ", ".join(settings.SEED_AGENT_ALLOW_HTTP_HOSTS)),
        ("SEED_AGENT_TIMEOUT_SECONDS", settings.SEED_AGENT_TIMEOUT_SECONDS),
        ("SEED_AGENT_STATUS_CACHE_SECONDS", settings.SEED_AGENT_STATUS_CACHE_SECONDS),
        ("SEED_AGENT_REASONING_EFFORT", settings.SEED_AGENT_REASONING_EFFORT),
        ("SEED_AGENT_THROTTLE_RATE", api_settings.DEFAULT_THROTTLE_RATES.get("agent")),
        ("SEED_AGENT_MAX_STREAMS_PER_ORG", settings.SEED_AGENT_MAX_STREAMS_PER_ORG),
        ("SEED_AGENT_MONTHLY_BUDGET_USD", settings.SEED_AGENT_MONTHLY_BUDGET_USD),
        ("SEED_AGENT_INPUT_PRICE_USD", settings.SEED_AGENT_INPUT_PRICE_USD),
        ("SEED_AGENT_OUTPUT_PRICE_USD", settings.SEED_AGENT_OUTPUT_PRICE_USD),
        ("SEED_AGENT_MAX_UPLOAD_MB", settings.SEED_AGENT_MAX_UPLOAD_MB),
        ("SEED_AGENT_MAX_PDF_PAGES", settings.SEED_AGENT_MAX_PDF_PAGES),
        ("SEED_AGENT_INDEX_TIME_LIMIT", settings.SEED_AGENT_INDEX_TIME_LIMIT),
        ("SEED_AGENT_DEFAULT_KNOWLEDGE_DIR", settings.SEED_AGENT_DEFAULT_KNOWLEDGE_DIR),
        ("SEED_AGENT_THREAD_WHEN_EAGER", settings.SEED_AGENT_THREAD_WHEN_EAGER),
    ]
    return [{"name": name, "value": value} for name, value in rows]


def embeddings(embedding_id: str | None) -> dict:
    """Passages with a vector from the model in use, from another (to read again), and without one"""
    counts = {"current": 0, "other_model": 0, "missing": 0}
    for model in (InventoryDocumentChunk, BuildingFileChunk, AgentKnowledgeChunk):
        totals = model.objects.aggregate(missing=Count("id", filter=Q(embedding_id="")), total=Count("id"))
        current = model.objects.filter(embedding_id=embedding_id).count() if embedding_id else 0
        counts["current"] += current
        counts["missing"] += totals["missing"]
        counts["other_model"] += totals["total"] - current - totals["missing"]
    return counts


def server_config() -> dict:
    """The settings, what the model server offers, and how many passages it has embedded"""
    try:
        llm = AgentLLM()
    except AgentLLMError as exc:
        return {"settings": settings_shown(), "llm": {"reachable": False, "error": str(exc)}, "embeddings": embeddings(None)}
    info = llm.status()
    info["location"] = "local" if llm.is_local else "remote"
    info["embedding_id"] = llm.embedding_id if llm.has_semantic_search else None
    return {"settings": settings_shown(), "llm": info, "embeddings": embeddings(info["embedding_id"])}


def _step(name: str, action: Callable[[], str]) -> dict:
    started = time.monotonic()
    try:
        detail, ok = action(), True
    except AgentLLMError as exc:
        detail, ok = str(exc), False
    return {"step": name, "ok": ok, "seconds": round(time.monotonic() - started, 2), "detail": detail}


def _models(llm: AgentLLM) -> str:
    names = llm.list_models(timeout=10)
    return f"{len(names)} models listed; chat model {llm.chat_model()}"


def _embedding(llm: AgentLLM) -> str:
    if not llm.has_semantic_search:
        return "no embedding model set: keyword search only"
    return f"{llm.embed([TEST_TEXT]).shape[1]} dimensions"


def _chat(llm: AgentLLM) -> str:
    reply = llm.chat([{"role": "user", "content": "Reply with the word OK."}], max_tokens=20)
    return "replied" if reply.strip() else "replied with no text"


def test_connection() -> list[dict]:
    """Try each thing the agent asks of the model server, in order, stopping at the first that fails. Spends a few tokens."""
    configured: list[AgentLLM] = []
    steps = [_step("configuration", lambda: _configure(configured))]
    if configured:
        llm = configured[0]
        for name, action in (("models", _models), ("embedding", _embedding), ("chat", _chat)):
            steps.append(_step(name, lambda action=action: action(llm)))
            if not steps[-1]["ok"]:
                break
    return steps


def _configure(configured: list[AgentLLM]) -> str:
    configured.append(AgentLLM())
    return "local model server" if configured[0].is_local else "allowed remote model server"
