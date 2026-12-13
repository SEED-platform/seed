"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Limits on questions to the SEED Agent: a request rate per user, and how many answers an organization streams at once.
"""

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


def _key(organization_id: int) -> str:
    return f"seed_agent_streams_{organization_id}"


def acquire_stream(organization_id: int) -> bool:
    """Take one of the organization's stream slots; False when all are in use. Pair with `release_stream`."""
    limit = settings.SEED_AGENT_MAX_STREAMS_PER_ORG
    if limit <= 0:
        return True
    key = _key(organization_id)
    # Expires so a slot leaked by a killed process frees itself
    cache.add(key, 0, timeout=settings.SEED_AGENT_TIMEOUT_SECONDS * 2)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.add(key, 1, timeout=settings.SEED_AGENT_TIMEOUT_SECONDS * 2)
        count = 1
    if count > limit:
        release_stream(organization_id)
        return False
    return True


def release_stream(organization_id: int) -> None:
    if settings.SEED_AGENT_MAX_STREAMS_PER_ORG <= 0:
        return
    key = _key(organization_id)
    try:
        if cache.decr(key) < 0:
            cache.set(key, 0, timeout=settings.SEED_AGENT_TIMEOUT_SECONDS * 2)
    except ValueError:  # expired: nothing to release
        pass
