"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging
import threading

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import connections
from django.db.models import Q
from django.utils import timezone

from seed.agent.documents import index_building_file, index_document, mark_failed
from seed.agent.knowledge import index_source
from seed.agent.llm import AgentLLMError
from seed.agent.status import stuck_after
from seed.models import AgentKnowledgeSource, BuildingFile, InventoryDocument, OrganizationAgent

logger = logging.getLogger(__name__)

# Applies in a Celery worker; reading in a thread of the web process (eager Celery) has no limit
LIMITS = {"soft_time_limit": settings.SEED_AGENT_INDEX_TIME_LIMIT, "time_limit": settings.SEED_AGENT_INDEX_TIME_LIMIT + 60}


def _too_long() -> str:
    return f"Reading took longer than {settings.SEED_AGENT_INDEX_TIME_LIMIT // 60} minutes."


def run_in_background(task, *args) -> None:
    """
    Queue a task of the agent. With eager Celery (local development without a worker) the task would run inside the request
    that asked for it, which for a manual of a thousand pages is minutes, so a thread of the web process runs it instead.
    """
    if settings.CELERY_TASK_ALWAYS_EAGER and settings.SEED_AGENT_THREAD_WHEN_EAGER:
        threading.Thread(target=_run_and_release, args=(task, args), name=f"seed-agent-{task.name}", daemon=True).start()
    else:
        task.delay(*args)


def _run_and_release(task, args) -> None:
    try:
        task(*args)
    finally:
        connections.close_all()


def _begin(item, organization) -> bool:
    """
    Mark that reading the item starts now, unless the organization's agent was switched off since it was queued (it is then
    no longer waiting) or another task is reading it
    """
    now = timezone.now()
    row = type(item).objects.filter(pk=item.pk)
    if not OrganizationAgent.is_available(organization):
        row.update(index_requested_at=None)
        return False
    # Queued times are ahead of now (see queued_until)
    being_read = Q(index_requested_at__gt=now - stuck_after(), index_requested_at__lte=now, index_error="")
    if not row.exclude(being_read).update(index_requested_at=now):
        return False
    item.index_requested_at = now
    return True


@shared_task(**LIMITS)
def index_inventory_document(document_id: int) -> str | None:
    """
    Read an inventory document for the SEED Agent. Never raises (an upload's request runs this directly when Celery is
    eager): problems are recorded on the document, or logged when they are the agent's configuration.
    """
    if not settings.SEED_AGENT_ENABLED:
        return None
    try:
        document = InventoryDocument.objects.select_related("property__organization").get(pk=document_id)
    except InventoryDocument.DoesNotExist:
        return None
    if not _begin(document, document.property.organization):
        return None
    try:
        return index_document(document)
    except SoftTimeLimitExceeded:
        mark_failed(document, _too_long())
    except AgentLLMError as exc:
        logger.warning("SEED Agent could not index inventory document %s: %s", document_id, exc)
    except Exception:
        logger.exception("SEED Agent could not index inventory document %s", document_id)
    return None


@shared_task(**LIMITS)
def index_knowledge_source(source_id: int) -> str | None:
    """Read a knowledge source (a default or an upload) into passages and embed them. Never raises, like the task above."""
    if not settings.SEED_AGENT_ENABLED:
        return None
    try:
        source = AgentKnowledgeSource.objects.select_related("organization").get(pk=source_id)
    except AgentKnowledgeSource.DoesNotExist:
        return None
    if not _begin(source, source.organization):
        return None
    try:
        return index_source(source)
    except SoftTimeLimitExceeded:
        mark_failed(source, _too_long())
    except AgentLLMError as exc:
        logger.warning("SEED Agent could not index knowledge source %s: %s", source_id, exc)
    except Exception:
        logger.exception("SEED Agent could not index knowledge source %s", source_id)
    return None


@shared_task(**LIMITS)
def index_agent_building_file(building_file_id: int) -> str | None:
    """Read a BuildingSync or HPXML file for the SEED Agent. Never raises, like the tasks above."""
    if not settings.SEED_AGENT_ENABLED:
        return None
    building_file = BuildingFile.objects.select_related("property_state__organization").filter(pk=building_file_id).first()
    if building_file is None or building_file.property_state is None:
        return None
    if not _begin(building_file, building_file.property_state.organization):
        return None
    try:
        return index_building_file(building_file)
    except SoftTimeLimitExceeded:
        mark_failed(building_file, _too_long())
    except AgentLLMError as exc:
        logger.warning("SEED Agent could not index building file %s: %s", building_file_id, exc)
    except Exception:
        logger.exception("SEED Agent could not index building file %s", building_file_id)
    return None
