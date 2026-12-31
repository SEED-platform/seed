"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Queues the reading of documents, BuildingSync files and reference files (one, an organization's or all), on upload, from
the reindex buttons and from `manage.py agent_index`.
"""

import logging
from collections.abc import Callable, Iterable

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from seed.agent import tasks
from seed.agent.status import being_read, queued_until, stuck_after
from seed.models import AgentKnowledgeSource, BuildingFile, InventoryDocument, OrganizationAgent

logger = logging.getLogger(__name__)

PENDING = "pending"  # never read, failed, or stuck
ALL = "all"
MODES = (PENDING, ALL)

SUPPORTED_FILE_TYPES = (
    InventoryDocument.PDF,
    InventoryDocument.DOCX,
    InventoryDocument.OSM,
    InventoryDocument.IDF,
    InventoryDocument.XML,
    InventoryDocument.TXT,
    InventoryDocument.MD,
)


def _in_flight() -> Q:
    """Asked for and not yet over, embedding included (a read clears `index_requested_at` when it ends), unless it was lost"""
    return Q(index_requested_at__gte=timezone.now() - stuck_after(), index_error="")


def _unread() -> Q:
    return Q(indexed_at__isnull=True) | ~Q(index_error="") | Q(indexed_at__lt=F("index_requested_at"))


def _agent_on(prefix: str) -> Q:
    """Organizations whose agent no one switched off (one with no agent row yet is on)"""
    return ~Q(**{f"{prefix}agent__enabled": False}) & ~Q(**{f"{prefix}agent__admin_disabled": True})


def in_access_level(documents, organization, access_level_instance):
    """The documents of the buildings a user at the access level instance may see"""
    return documents.filter(
        property__organization=organization,
        property__access_level_instance__organization_id=organization.id,
        property__access_level_instance__lft__gte=access_level_instance.lft,
        property__access_level_instance__rgt__lte=access_level_instance.rgt,
    )


def documents_to_read(mode: str = PENDING, *, organization=None, properties=None, access_level_instance=None):
    """Readable documents of the organization (or every one), not already being read; with PENDING, only the unread"""
    documents = InventoryDocument.objects.filter(_agent_on("property__organization__"), file_type__in=SUPPORTED_FILE_TYPES).exclude(
        property=None
    )
    if organization is not None:
        documents = documents.filter(property__organization=organization)
    if access_level_instance is not None:
        documents = in_access_level(documents, organization, access_level_instance)
    if properties is not None:
        documents = documents.filter(property__in=properties)
    documents = documents.exclude(_in_flight())
    return documents.filter(_unread()) if mode == PENDING else documents


def building_files_in_access_level(building_files, organization, access_level_instance):
    """The building files on the current states of the buildings a user at the access level instance may see"""
    return building_files.filter(
        property_state__propertyview__property__organization=organization,
        property_state__propertyview__property__access_level_instance__organization_id=organization.id,
        property_state__propertyview__property__access_level_instance__lft__gte=access_level_instance.lft,
        property_state__propertyview__property__access_level_instance__rgt__lte=access_level_instance.rgt,
    ).distinct()


def building_files_to_read(mode: str = PENDING, *, organization=None, states=None, access_level_instance=None):
    """
    The BuildingSync and HPXML files on the current states of the organization's (or every) property views, not already being
    read; with PENDING, only the unread
    """
    files = BuildingFile.objects.filter(
        _agent_on("property_state__organization__"), file_type__in=(BuildingFile.BUILDINGSYNC, BuildingFile.HPXML)
    ).filter(property_state__propertyview__isnull=False)
    if organization is not None:
        files = files.filter(property_state__organization=organization)
    if states is not None:
        files = files.filter(property_state__in=states)
    if access_level_instance is not None:
        files = building_files_in_access_level(files, organization, access_level_instance)
    files = files.exclude(_in_flight()).distinct()
    return files.filter(_unread()) if mode == PENDING else files


def read_new_building_files(organization, *, states=None) -> None:
    """
    Once the transaction commits, have the agent read the organization's BuildingSync and HPXML files that are on a property view
    and were never read nor tried: after a file is imported, or merged and so copied to the new state
    """
    if not OrganizationAgent.is_available(organization):
        return
    files = building_files_to_read(PENDING, organization=organization, states=states).filter(
        indexed_at=None, index_requested_at=None, index_error=""
    )
    transaction.on_commit(lambda: queue_building_files(list(files.values_list("pk", flat=True))))


def sources_to_read(mode: str = PENDING, *, organization=None):
    """Reference files of the organization (or every one), not already being read; with PENDING, only the unread"""
    sources = AgentKnowledgeSource.objects.filter(_agent_on("organization__"))
    if organization is not None:
        sources = sources.filter(organization=organization)
    sources = sources.exclude(_in_flight())
    return sources.filter(_unread()) if mode == PENDING else sources


def _start(model, ids: list[int], task, run: Callable | None) -> int:
    """
    Mark the items as asked for and start the task for each that is not being read now; returns how many started. The agent is optional, so a task that
    can't be started (e.g., the broker is down) is logged and its item un-marked, to be read when next asked, rather than
    failing the upload or import that asked.
    """
    ids = list(model.objects.filter(pk__in=ids).exclude(being_read()).values_list("pk", flat=True))
    model.objects.filter(pk__in=ids).update(index_requested_at=queued_until(), index_error="")
    started = 0
    for pk in ids:
        try:
            (run or tasks.run_in_background)(task, pk)
        except Exception:
            logger.exception("SEED Agent could not queue %s for %s %s", task.name, model.__name__, pk)
            model.objects.filter(pk=pk).update(index_requested_at=None)
        else:
            started += 1
    return started


def queue_documents(document_ids: Iterable[int], run: Callable | None = None) -> int:
    """Have the agent read the documents (with `run(task, id)`, by default in the background); returns how many"""
    return _start(InventoryDocument, list(document_ids), tasks.index_inventory_document, run)


def queue_building_files(building_file_ids: Iterable[int], run: Callable | None = None) -> int:
    """Have the agent read the BuildingSync and HPXML files; returns how many"""
    return _start(BuildingFile, list(building_file_ids), tasks.index_agent_building_file, run)


def queue_sources(source_ids: Iterable[int], run: Callable | None = None) -> int:
    """Have the agent read the reference files (with `run(task, id)`, by default in the background); returns how many"""
    ids = list(AgentKnowledgeSource.objects.filter(_agent_on("organization__"), pk__in=list(source_ids)).values_list("pk", flat=True))
    return _start(AgentKnowledgeSource, ids, tasks.index_knowledge_source, run)


def queue_pending(organization) -> int:
    """Read what was skipped while the organization's agent was off, or never finished"""
    documents = documents_to_read(PENDING, organization=organization).values_list("pk", flat=True)
    building_files = building_files_to_read(PENDING, organization=organization).values_list("pk", flat=True)
    sources = sources_to_read(PENDING, organization=organization).values_list("pk", flat=True)
    return queue_documents(documents) + queue_building_files(building_files) + queue_sources(sources)
