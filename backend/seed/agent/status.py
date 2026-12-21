"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Whether the SEED Agent has read a property document or a reference file.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

STATUS_INDEXED = "indexed"
STATUS_PENDING = "pending"
STATUS_FAILED = "failed"


def stuck_after() -> timedelta:
    """How long a read may stay unfinished before it counts as lost"""
    return timedelta(seconds=2 * settings.SEED_AGENT_INDEX_TIME_LIMIT)


def stuck_message() -> str:
    return f"Reading did not finish within {int(stuck_after().total_seconds()) // 60} minutes. Read it again."


def state(item) -> tuple[str, str]:
    """(status, error) of a document or source: indexed, pending, or failed (a read that never finished is failed)"""
    if item.index_error:
        return STATUS_FAILED, item.index_error
    requested = item.index_requested_at
    if requested and (item.indexed_at is None or item.indexed_at < requested):
        return (STATUS_FAILED, stuck_message()) if timezone.now() - requested >= stuck_after() else (STATUS_PENDING, "")
    return (STATUS_INDEXED, "") if item.indexed_at else (STATUS_PENDING, "")
