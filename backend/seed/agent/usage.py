"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

How much an organization's agent can read: its reference library (knowledge sources) and the documents uploaded for its
properties. Sizes are "contexts" (the searchable passages), characters, and estimated tokens. And how many tokens the agent
has spent for each organization and user (see seed.agent.metering). Only counts leave this module, never text.
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, Length
from django.utils import timezone

from seed.agent.documents import document_state
from seed.agent.indexing import in_access_level
from seed.agent.knowledge import default_sources
from seed.agent.metering import estimate_tokens
from seed.agent.status import STATUS_FAILED, STATUS_PENDING, state
from seed.landing.models import SEEDUser
from seed.lib.superperms.orgs.models import AccessLevelInstance, Organization
from seed.models import (
    AgentKnowledgeChunk,
    AgentKnowledgeSource,
    AgentUsage,
    InventoryDocument,
    InventoryDocumentChunk,
    OrganizationAgent,
    PropertyView,
)

MAX_FAILED_LISTED = 50


def _usage(contexts: int, characters: int, embedded: int) -> dict:
    return {"contexts": contexts, "tokens": estimate_tokens(characters), "embedded_contexts": embedded}


def source_summaries(organization: Organization) -> list[dict]:
    """The organization's knowledge sources with their sizes, newest first. Another organization's are never included."""
    sources = (
        AgentKnowledgeSource.objects.filter(organization=organization)
        .annotate(
            contexts=Count("chunks"),
            characters=Coalesce(Sum(Length("chunks__text")), 0),
            embedded=Count("chunks", filter=~Q(chunks__embedding_id="")),
        )
        .order_by("-created", "-id")
    )
    summaries = []
    for source in sources:
        status, error = state(source)
        summaries.append(
            {
                "id": source.id,
                "name": source.name,
                "kind": source.get_kind_display(),
                "origin": "default" if source.default_key else "upload",
                "default_key": source.default_key or None,
                "filename": source.filename or None,
                "created": source.created,
                "status": status,
                "indexed_at": source.indexed_at,
                "error": error or None,
                **_usage(source.contexts, source.characters, source.embedded),
            }
        )
    return summaries


def source_summary(source: AgentKnowledgeSource) -> dict:
    """One of the organization's sources, as `source_summaries` describes it"""
    return next(summary for summary in source_summaries(source.organization) if summary["id"] == source.id)


def knowledge_usage(organization: Organization) -> dict:
    totals = AgentKnowledgeChunk.objects.filter(source__organization=organization).aggregate(
        contexts=Count("id"), characters=Coalesce(Sum(Length("text")), 0), embedded=Count("id", filter=~Q(embedding_id=""))
    )
    sources = AgentKnowledgeSource.objects.filter(organization=organization).count()
    return {"sources": sources, **_usage(totals["contexts"], totals["characters"], totals["embedded"])}


def document_usage(organization: Organization, access_level_instance: AccessLevelInstance | None = None) -> dict:
    """Counts of the documents the agent has read; with an access level instance, only those of buildings it may see"""
    chunks = InventoryDocumentChunk.objects.filter(document__property__organization=organization)
    documents = InventoryDocument.objects.filter(property__organization=organization)
    if access_level_instance is not None:
        # nested-set bounds overlap between organizations, so the instance must also be in this organization's tree
        scope = {
            "access_level_instance__organization_id": organization.id,
            "access_level_instance__lft__gte": access_level_instance.lft,
            "access_level_instance__rgt__lte": access_level_instance.rgt,
        }
        chunks = chunks.filter(**{f"document__property__{key}": value for key, value in scope.items()})
        documents = documents.filter(**{f"property__{key}": value for key, value in scope.items()})
    totals = chunks.aggregate(
        contexts=Count("id"), characters=Coalesce(Sum(Length("text")), 0), embedded=Count("id", filter=~Q(embedding_id=""))
    )
    return {"documents": documents.count(), **_usage(totals["contexts"], totals["characters"], totals["embedded"])}


def reading_status(organization: Organization, access_level_instance: AccessLevelInstance) -> dict:
    """
    How many documents of the buildings the user may see are read, being read, failed (or stuck) or not readable, and the
    latest failed ones, each with a property view to open
    """
    documents = in_access_level(InventoryDocument.objects.all(), organization, access_level_instance)
    counts = dict.fromkeys(("indexed", "pending", "failed", "unsupported"), 0)
    in_progress = 0  # pending ones that were asked for, as opposed to never read
    failed_ids = []
    fields = ("id", "file_type", "indexed_at", "index_requested_at", "index_error")
    for document in documents.only(*fields).order_by("-created", "-id"):
        status, _ = document_state(document)
        counts[status] += 1
        in_progress += status == STATUS_PENDING and document.index_requested_at is not None
        if status == STATUS_FAILED:
            failed_ids.append(document.id)

    latest_view = PropertyView.objects.filter(property=OuterRef("property")).order_by("-cycle__end", "-id")
    failed = (
        documents.filter(id__in=failed_ids[:MAX_FAILED_LISTED])
        .annotate(view_id=Subquery(latest_view.values("id")[:1]), view_name=Subquery(latest_view.values("state__property_name")[:1]))
        .order_by("-created", "-id")
    )
    return {
        "counts": counts,
        "in_progress": in_progress,
        "failed": [
            {
                "id": document.id,
                "filename": document.filename,
                "property_view_id": document.view_id,
                "property_name": document.view_name,
                "error": document_state(document)[1],
                "created": document.created,
            }
            for document in failed
        ],
    }


def config_summary(organization: Organization, access_level_instance: AccessLevelInstance | None = None) -> dict:
    """
    What the agent settings page shows: the agent's switches, its sources and their sizes, the defaults on offer, and the size of
    the documents read for the buildings the user may see
    """
    agent = OrganizationAgent.for_organization(organization)
    sources = source_summaries(organization)
    added = {source["default_key"] for source in sources if source["default_key"]}
    return {
        "agent": {"enabled": agent.enabled, "admin_disabled": agent.admin_disabled, "use_reference_library": agent.use_reference_library},
        "knowledge": {"sources": sources, "totals": knowledge_usage(organization)},
        "defaults": [
            {
                "key": default.key,
                "name": default.name,
                "kind": dict(AgentKnowledgeSource.KINDS)[default.kind],
                "description": default.description,
                "added": default.key in added,
            }
            for default in default_sources().values()
        ],
        "documents": document_usage(organization, access_level_instance),
        "reading": reading_status(organization, access_level_instance) if access_level_instance is not None else None,
    }


def admin_usage() -> dict:
    """Every organization's agent size, for superusers: counts only"""
    enabled = {
        agent.organization_id: agent.is_on for agent in OrganizationAgent.objects.only("organization_id", "enabled", "admin_disabled")
    }

    def grouped(model, organization_field: str):
        rows = model.objects.values(organization_field).annotate(
            contexts=Count("id"), characters=Coalesce(Sum(Length("text")), 0), embedded=Count("id", filter=~Q(embedding_id=""))
        )
        return {row[organization_field]: row for row in rows}

    admin_disabled = dict(OrganizationAgent.objects.values_list("organization_id", "admin_disabled"))
    knowledge = grouped(AgentKnowledgeChunk, "source__organization_id")
    documents = grouped(InventoryDocumentChunk, "document__property__organization_id")
    source_counts = dict(AgentKnowledgeSource.objects.values_list("organization_id").annotate(n=Count("id")))
    document_counts = dict(
        InventoryDocument.objects.exclude(property=None).values_list("property__organization_id").annotate(n=Count("id"))
    )

    organizations = []
    totals = {"organizations": 0, "sources": 0, "documents": 0, "contexts": 0, "tokens": 0, "embedded_contexts": 0}
    for organization in Organization.objects.order_by("name", "id").values("id", "name", "parent_org_id"):
        organization_id = organization["id"]
        reference = knowledge.get(organization_id, {})
        uploaded = documents.get(organization_id, {})
        reference_usage = {
            "sources": source_counts.get(organization_id, 0),
            **_usage(reference.get("contexts", 0), reference.get("characters", 0), reference.get("embedded", 0)),
        }
        uploaded_usage = {
            "documents": document_counts.get(organization_id, 0),
            **_usage(uploaded.get("contexts", 0), uploaded.get("characters", 0), uploaded.get("embedded", 0)),
        }
        contexts = reference_usage["contexts"] + uploaded_usage["contexts"]
        tokens = reference_usage["tokens"] + uploaded_usage["tokens"]
        organizations.append(
            {
                "id": organization_id,
                "name": organization["name"],
                "parent_org_id": organization["parent_org_id"],
                "agent_enabled": enabled.get(organization_id, True),
                "agent_admin_disabled": admin_disabled.get(organization_id, False),
                "knowledge": reference_usage,
                "documents": uploaded_usage,
                "contexts": contexts,
                "tokens": tokens,
            }
        )
        totals["organizations"] += 1
        totals["sources"] += reference_usage["sources"]
        totals["documents"] += uploaded_usage["documents"]
        totals["contexts"] += contexts
        totals["tokens"] += tokens
        totals["embedded_contexts"] += reference_usage["embedded_contexts"] + uploaded_usage["embedded_contexts"]
    return {"organizations": organizations, "totals": totals, "embedding_model": settings.SEED_AGENT_EMBED_MODEL or None}


def _spent() -> dict:
    """The aggregates of AgentUsage rows that every table of `token_usage` shows"""
    return {
        "requests": Count("id"),
        "prompt_tokens": Coalesce(Sum("prompt_tokens"), 0),
        "completion_tokens": Coalesce(Sum("completion_tokens"), 0),
        "embedding_tokens": Coalesce(Sum("embedding_tokens"), 0),
        "estimated_requests": Count("id", filter=Q(estimated_calls__gt=0)),
        "last_used": Max("created"),
    }


def _with_total(row: dict) -> dict:
    return {**row, "total_tokens": row["prompt_tokens"] + row["completion_tokens"] + row["embedding_tokens"]}


def token_usage(days: int | None = None) -> dict:
    """
    The tokens the agent spent, for each organization and for each user in each organization, over the last `days` days (all
    time if None). For superusers: counts and who spent them, never what was asked.
    """
    rows = AgentUsage.objects.all()
    since = None
    if days is not None:
        since = timezone.now() - timedelta(days=days)
        rows = rows.filter(created__gte=since)

    by_organization = {row["organization_id"]: row for row in rows.values("organization_id").annotate(**_spent()).order_by()}
    by_user = list(rows.values("organization_id", "user_id").annotate(**_spent()).order_by())
    by_feature = list(rows.values("feature").annotate(**_spent()).order_by())
    totals = rows.aggregate(**_spent())

    users_per_organization: dict[int, int] = {}
    for row in by_user:
        if row["user_id"] is not None:
            users_per_organization[row["organization_id"]] = users_per_organization.get(row["organization_id"], 0) + 1
    enabled = {
        agent.organization_id: agent.is_on for agent in OrganizationAgent.objects.only("organization_id", "enabled", "admin_disabled")
    }
    empty = dict.fromkeys(("requests", "prompt_tokens", "completion_tokens", "embedding_tokens", "estimated_requests"), 0)
    organizations = []
    for organization in Organization.objects.values("id", "name", "parent_org_id"):
        spent = {key: value for key, value in by_organization.get(organization["id"], {}).items() if key != "organization_id"}
        organizations.append(
            _with_total(
                {
                    "id": organization["id"],
                    "name": organization["name"],
                    "parent_org_id": organization["parent_org_id"],
                    "agent_enabled": enabled.get(organization["id"], True),
                    "users": users_per_organization.get(organization["id"], 0),
                    "last_used": None,
                    **empty,
                    **spent,
                }
            )
        )
    organizations.sort(key=lambda row: (-row["total_tokens"], row["name"].lower(), row["id"]))
    names = {organization["id"]: organization["name"] for organization in organizations}

    people = {
        person["id"]: person
        for person in SEEDUser.objects.filter(pk__in={row["user_id"] for row in by_user if row["user_id"] is not None}).values(
            "id", "email", "first_name", "last_name"
        )
    }
    users = []
    for row in by_user:
        person = people.get(row["user_id"])
        users.append(
            _with_total(
                {
                    "organization_id": row["organization_id"],
                    "organization_name": names.get(row["organization_id"], ""),
                    # No user: work nobody started (reading an uploaded document), or a user who has since been deleted
                    "user_id": row["user_id"],
                    "email": person["email"] if person else None,
                    "name": f"{person['first_name']} {person['last_name']}".strip() if person else None,
                    **{key: value for key, value in row.items() if key not in ("organization_id", "user_id")},
                }
            )
        )
    users.sort(key=lambda row: (-row["total_tokens"], row["organization_name"].lower(), row["email"] or ""))

    labels = dict(AgentUsage.FEATURES)
    features = [_with_total({"feature": row["feature"], "label": labels.get(row["feature"], row["feature"]), **row}) for row in by_feature]
    features.sort(key=lambda row: -row["total_tokens"])

    return {
        "period": {"days": days, "since": since},
        "totals": _with_total(totals),
        "organizations": organizations,
        "users": users,
        "features": features,
    }
