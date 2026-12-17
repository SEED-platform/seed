"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Limits on questions to the SEED Agent: a request rate per user, and how many answers an organization streams at once.
"""

import time
import uuid
from collections.abc import Generator
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle


class AgentRateThrottle(SimpleRateThrottle):
    """Questions per user, across the agent's streaming endpoints (`SEED_AGENT_THROTTLE_RATE`)"""

    scope = "agent"

    def get_rate(self):
        # Read at use, so overriding the setting in tests works
        return api_settings.DEFAULT_THROTTLE_RATES.get(self.scope)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


@dataclass(frozen=True)
class StreamSlot:
    """
    One of an organization's stream slots, held by the stream with its token. Each slot is its own cache entry with its own
    expiry, so one stream's slot expiring never forgets another's, and a stream can only release the slot it took.
    """

    key: str | None  # None when the number of streams is not limited
    token: str


def _lease_seconds() -> int:
    return settings.SEED_AGENT_TIMEOUT_SECONDS * 2


def acquire_stream(organization_id: int) -> StreamSlot | None:
    """Take one of the organization's stream slots; None when all are in use. Pair with `release_stream`."""
    limit = settings.SEED_AGENT_MAX_STREAMS_PER_ORG
    if limit <= 0:
        return StreamSlot(None, "")
    token = uuid.uuid4().hex
    for number in range(limit):
        key = f"seed_agent_stream_{organization_id}_{number}"
        # add() is atomic, so one stream gets a free slot. A slot expires, so one a killed process held frees itself
        if cache.add(key, token, timeout=_lease_seconds()):
            return StreamSlot(key, token)
    return None


def renew_stream(slot: StreamSlot) -> None:
    """Keep the slot for the stream while it goes on, unless it expired and another stream may have it"""
    if slot.key is not None and cache.get(slot.key) == slot.token:
        cache.touch(slot.key, _lease_seconds())


def release_stream(slot: StreamSlot) -> None:
    # Not a slot another stream took after this one's expired
    if slot.key is not None and cache.get(slot.key) == slot.token:
        cache.delete(slot.key)


def hold_stream(slot: StreamSlot, events: Generator[dict]) -> Generator[dict]:
    """Pass the events on, renewing the slot as they come, so that a long answer is not forgotten while it is still being written"""
    renewed = time.monotonic()
    try:
        for event in events:
            if time.monotonic() - renewed >= _lease_seconds() / 4:
                renew_stream(slot)
                renewed = time.monotonic()
            yield event
    finally:
        events.close()
