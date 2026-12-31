"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Counts the tokens the agent spends for each question or document, records them once per organization and user (counts
only), and checks the monthly budgets of the organization and of the server.
"""

import logging
import time
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db.models import F, Sum
from django.utils import timezone

from seed.models import AgentUsage, OrganizationAgent

logger = logging.getLogger(__name__)

CHARACTERS_PER_TOKEN = 4  # the usual rough estimate; the agent has no tokenizer of its own
BUDGET_WARNING_SHARE = 0.8  # owners and superusers are warned once this much of a monthly budget is spent
BUDGET_CHECK_SECONDS = 30  # how long a meter reuses the month's total (reading a long manual makes many calls)


def estimate_tokens(characters: int) -> int:
    return -(-characters // CHARACTERS_PER_TOKEN)


def reported_tokens(usage: Any) -> tuple[int, int] | None:
    """
    The (prompt, completion) tokens in the `usage` of a model server's reply, or None when it reported none. Some servers
    leave `usage` out, and some send zeros (LM Studio does for embeddings), so zeros count as not reported.
    """
    if not isinstance(usage, dict):
        return None
    counts = []
    for key in ("prompt_tokens", "completion_tokens"):
        value = usage.get(key) or 0
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        counts.append(value)
    return (counts[0], counts[1]) if sum(counts) > 0 else None


def month_start(now: datetime | None = None) -> datetime:
    """The first instant of the current month, in the server's time zone"""
    return timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(organization_id: int) -> int:
    """The tokens the organization's agent has spent since the month began (chat and embeddings)"""
    total = AgentUsage.objects.filter(organization_id=organization_id, created__gte=month_start()).aggregate(
        tokens=Sum(F("prompt_tokens") + F("completion_tokens") + F("embedding_tokens"))
    )["tokens"]
    return total or 0


def budget_status(agent: OrganizationAgent) -> dict | None:
    """The month's spending against the organization's token budget, or None when it has no budget"""
    budget = agent.monthly_token_budget
    if budget is None:
        return None
    spent = spent_this_month(agent.organization_id)
    share = spent / budget if budget else 1.0
    return {"budget": budget, "spent": spent, "share": round(share, 3), "warning": share >= BUDGET_WARNING_SHARE, "exhausted": share >= 1}


def server_cost(prompt_tokens: int, completion_tokens: int, embedding_tokens: int) -> float:
    """
    What tokens cost in US dollars at the prices in the settings.
    shortcut: one price for every prompt length and model, set a higher price if the model charges more for long prompts
    """
    input_price, output_price = settings.SEED_AGENT_INPUT_PRICE_USD or 0, settings.SEED_AGENT_OUTPUT_PRICE_USD or 0
    return ((prompt_tokens + embedding_tokens) * input_price + completion_tokens * output_price) / 1_000_000


def server_spent_this_month() -> float:
    """The US dollars every organization's agent has spent since the month began"""
    tokens = AgentUsage.objects.filter(created__gte=month_start()).aggregate(
        prompt=Sum("prompt_tokens"), completion=Sum("completion_tokens"), embedding=Sum("embedding_tokens")
    )
    return server_cost(tokens["prompt"] or 0, tokens["completion"] or 0, tokens["embedding"] or 0)


def server_budget_status() -> dict | None:
    """The month's spending of all organizations against the server's budget, in US dollars, or None when it has no budget"""
    budget = settings.SEED_AGENT_MONTHLY_BUDGET_USD
    if budget is None:
        return None
    spent = server_spent_this_month()
    share = spent / budget if budget else 1.0
    return {
        "budget": budget,
        "spent": round(spent, 4),
        "share": round(share, 3),
        "warning": share >= BUDGET_WARNING_SHARE,
        "exhausted": share >= 1,
    }


class UsageMeter:
    """The tokens of the calls made for one question or one document, recorded for an organization and a user (if any)"""

    def __init__(self, organization_id: int, user_id: int | None, feature: str):
        self.organization_id = organization_id
        self.user_id = user_id
        self.feature = feature
        self._month: tuple[float, int | None, int] | None = None  # (when read, budget, spent before this meter)
        self._server_month: tuple[float, float] | None = None  # (when read, US dollars all organizations spent, without this meter's)
        self._reset()

    def _reset(self) -> None:
        self.chat_model = ""
        self.chat_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.embedding_model = ""
        self.embedding_calls = 0
        self.embedding_tokens = 0
        self.estimated_calls = 0

    def add_chat(self, model: str, prompt_tokens: int, completion_tokens: int, *, estimated: bool = False) -> None:
        self.chat_model = model
        self.chat_calls += 1
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.estimated_calls += int(estimated)

    def add_embedding(self, model: str, tokens: int, *, estimated: bool = False) -> None:
        self.embedding_model = model
        self.embedding_calls += 1
        self.embedding_tokens += tokens
        self.estimated_calls += int(estimated)

    def tokens(self) -> int:
        """What this meter counted and has not recorded yet"""
        return self.prompt_tokens + self.completion_tokens + self.embedding_tokens

    def budget_spent(self) -> bool:
        """Whether the organization's monthly token budget is spent, with what this meter counted so far"""
        if self._month is None or time.monotonic() - self._month[0] > BUDGET_CHECK_SECONDS:
            budget = (
                OrganizationAgent.objects.filter(organization_id=self.organization_id)
                .values_list("monthly_token_budget", flat=True)
                .first()
            )
            spent = spent_this_month(self.organization_id) if budget is not None else 0
            self._month = (time.monotonic(), budget, spent)
        _, budget, spent = self._month
        return budget is not None and spent + self.tokens() >= budget

    def _cost(self) -> float:
        """What this meter counted and has not recorded yet, in US dollars"""
        return server_cost(self.prompt_tokens, self.completion_tokens, self.embedding_tokens)

    def server_budget_spent(self) -> bool:
        """Whether the server's monthly budget, for all organizations together, is spent, with what this meter counted so far"""
        budget = settings.SEED_AGENT_MONTHLY_BUDGET_USD
        if budget is None:
            return False
        if self._server_month is None or time.monotonic() - self._server_month[0] > BUDGET_CHECK_SECONDS:
            self._server_month = (time.monotonic(), server_spent_this_month())
        return self._server_month[1] + self._cost() >= budget

    def record(self) -> None:
        """Save what was counted since the last record, if any call was made. Never raises: usage must not break an answer."""
        if not (self.chat_calls or self.embedding_calls):
            return
        try:
            AgentUsage.objects.create(
                organization_id=self.organization_id,
                user_id=self.user_id,
                feature=self.feature,
                chat_model=self.chat_model,
                chat_calls=self.chat_calls,
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
                embedding_model=self.embedding_model,
                embedding_calls=self.embedding_calls,
                embedding_tokens=self.embedding_tokens,
                estimated_calls=self.estimated_calls,
            )
        except Exception:
            logger.exception("SEED Agent could not record its token usage")
        if self._month is not None:
            # what was just recorded is part of the month's total the meter already read
            read_at, budget, spent = self._month
            self._month = (read_at, budget, spent + self.tokens())
        if self._server_month is not None:
            self._server_month = (self._server_month[0], self._server_month[1] + self._cost())
        self._reset()
