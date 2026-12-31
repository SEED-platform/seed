"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Whether the SEED Agent has read a property document or a reference file.
"""

from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

STATUS_INDEXED = "indexed"
STATUS_PENDING = "pending"
STATUS_FAILED = "failed"
# How long a read may wait in the queue; until then it can't be asked for again, even if the queue was lost
QUEUE_ALLOWANCE = timedelta(hours=12)


def stuck_after() -> timedelta:
    """How long a read may stay unfinished, once it started, before it counts as lost"""
    return timedelta(seconds=2 * settings.SEED_AGENT_INDEX_TIME_LIMIT)


def being_read() -> Q:
    """Items that a task is reading now; the time of a queued one is ahead of now (see queued_until)"""
    now = timezone.now()
    return Q(index_requested_at__gt=now - stuck_after(), index_requested_at__lte=now, index_error="")


def queued_until() -> datetime:
    """
    What `index_requested_at` is set to when a read is queued: a time ahead, by when it should have started. A long queue (a
    bulk import's files) is then not mistaken for lost reads. The task sets it to the present when it starts.
    """
    return timezone.now() + QUEUE_ALLOWANCE


def stuck_message() -> str:
    return "Reading did not finish. Read it again."


def state(item) -> tuple[str, str]:
    """(status, error) of a document or source: indexed, pending, or failed (a read that never finished is failed)"""
    if item.index_error:
        return STATUS_FAILED, item.index_error
    requested = item.index_requested_at
    if requested and (item.indexed_at is None or item.indexed_at < requested):
        return (STATUS_FAILED, stuck_message()) if timezone.now() - requested >= stuck_after() else (STATUS_PENDING, "")
    return (STATUS_INDEXED, "") if item.indexed_at else (STATUS_PENDING, "")
