"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

How much an organization's agent can read: its reference library (knowledge sources) and the documents uploaded for its
properties. Sizes are "contexts" (the searchable passages), characters, and estimated tokens. Only counts leave this module,
never text.
"""

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce, Length

from seed.agent.knowledge import default_sources, estimate_tokens, source_status
from seed.lib.superperms.orgs.models import AccessLevelInstance, Organization
from seed.models import AgentKnowledgeChunk, AgentKnowledgeSource, InventoryDocument, InventoryDocumentChunk, OrganizationAgent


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
    return [
        {
            "id": source.id,
            "name": source.name,
            "kind": source.get_kind_display(),
            "origin": "default" if source.default_key else "upload",
            "default_key": source.default_key or None,
            "filename": source.filename or None,
            "created": source.created,
            "status": source_status(source),
            "indexed_at": source.indexed_at,
            "error": source.index_error or None,
            **_usage(source.contexts, source.characters, source.embedded),
        }
        for source in sources
    ]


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


def config_summary(organization: Organization, access_level_instance: AccessLevelInstance | None = None) -> dict:
    """
    What the agent settings page shows: the agent's switches, its sources and their sizes, the defaults on offer, and the size of
    the documents read for the buildings the user may see
    """
    agent = OrganizationAgent.for_organization(organization)
    sources = source_summaries(organization)
    added = {source["default_key"] for source in sources if source["default_key"]}
    return {
        "agent": {"enabled": agent.enabled, "use_reference_library": agent.use_reference_library},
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
    }


def admin_usage() -> dict:
    """Every organization's agent size, for superusers: counts only"""
    enabled = dict(OrganizationAgent.objects.values_list("organization_id", "enabled"))

    def grouped(model, organization_field: str):
        rows = model.objects.values(organization_field).annotate(
            contexts=Count("id"), characters=Coalesce(Sum(Length("text")), 0), embedded=Count("id", filter=~Q(embedding_id=""))
        )
        return {row[organization_field]: row for row in rows}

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
