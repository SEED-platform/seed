"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser

from seed.agent.admin import server_config, test_connection
from seed.agent.documents import XML_FILE_TYPES, is_supported
from seed.agent.indexing import (
    ALL,
    MODES,
    PENDING,
    building_files_in_access_level,
    building_files_to_read,
    documents_to_read,
    in_access_level,
    queue_building_files,
    queue_documents,
    queue_pending,
    queue_sources,
    sources_to_read,
)
from seed.agent.knowledge import ALLOWED_EXTENSIONS, UnknownDefaultError, add_defaults
from seed.agent.metering import budget_status
from seed.agent.question_map import question_map
from seed.agent.usage import admin_usage, config_summary, source_summary, token_usage
from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance, Organization
from seed.models import AgentKnowledgeSource, BuildingFile, InventoryDocument, OrganizationAgent
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.upload_checks import extension_of, upload_problem
from seed.views.v4.agent_helpers import body_of, error, requires_agent

logger = logging.getLogger(__name__)

MAX_DEFAULT_KEYS = 20
SOURCE_ID = AutoSchemaHelper.path_id_field("Knowledge source ID", name="source_id")
USAGE_FIELDS = {"contexts": "integer", "tokens": "integer", "embedded_contexts": "integer"}
SOURCE_SCHEMA = {
    "id": "integer",
    "name": "string",
    "kind": "string",
    "origin": "string",
    "default_key": "string",
    "filename": "string",
    "created": "string",
    "status": "string",
    "indexed_at": "string",
    "error": "string",
    **USAGE_FIELDS,
}
CONFIG_SCHEMA = {
    "agent": {
        "enabled": "boolean",
        "admin_disabled": "boolean",
        "use_reference_library": "boolean",
        "property_questions": "boolean",
        "inventory_questions": "boolean",
        "efficiency_advice": "boolean",
    },
    "knowledge": {"sources": [SOURCE_SCHEMA], "totals": {"sources": "integer", **USAGE_FIELDS}},
    "budget": {"budget": "integer", "spent": "integer", "share": "number", "warning": "boolean", "exhausted": "boolean"},
    "defaults": [{"key": "string", "name": "string", "kind": "string", "description": "string", "added": "boolean"}],
    "documents": {"documents": "integer", **USAGE_FIELDS},
}
QUESTION_COUNTS = {"questions": "integer", "available": "integer", "needs_data": "integer", "planned": "integer"}
QUESTIONS_SCHEMA = {
    "data": [{"fact": "string", "has": "boolean"}],
    "scopes": [
        {
            "agent": "string",
            "counts": QUESTION_COUNTS,
            "topics": [
                {
                    "id": "string",
                    "title": "string",
                    "summary": "string",
                    "counts": QUESTION_COUNTS,
                    "questions": [
                        {
                            "id": "string",
                            "text": "string",
                            "intent": "string",
                            "support": "string",
                            "interest": "string",
                            "source": "string",
                            "state": "string",
                            "requires": ["string"],
                            "missing": ["string"],
                            "notes": "string",
                            "leads_to": [{"id": "string", "text": "string", "why": "string"}],
                        }
                    ],
                }
            ],
        }
    ],
}
ADMIN_USAGE_SCHEMA = {
    "organizations": [
        {
            "id": "integer",
            "name": "string",
            "parent_org_id": "integer",
            "agent_enabled": "boolean",
            "agent_admin_disabled": "boolean",
            "monthly_token_budget": "integer",
            "spent_this_month": "integer",
            "knowledge": {"sources": "integer", **USAGE_FIELDS},
            "documents": {"documents": "integer", **USAGE_FIELDS},
            "contexts": "integer",
            "tokens": "integer",
        }
    ],
    "totals": {
        "organizations": "integer",
        "sources": "integer",
        "documents": "integer",
        "contexts": "integer",
        "tokens": "integer",
        "embedded_contexts": "integer",
    },
    "embedding_model": "string",
}
SPENT_FIELDS = {
    "requests": "integer",
    "prompt_tokens": "integer",
    "completion_tokens": "integer",
    "embedding_tokens": "integer",
    "total_tokens": "integer",
    "estimated_requests": "integer",
    "last_used": "string",
}
TOKEN_USAGE_SCHEMA = {
    "period": {"days": "integer", "since": "string"},
    "totals": SPENT_FIELDS,
    "organizations": [
        {"id": "integer", "name": "string", "parent_org_id": "integer", "agent_enabled": "boolean", "users": "integer", **SPENT_FIELDS}
    ],
    "users": [
        {
            "organization_id": "integer",
            "organization_name": "string",
            "user_id": "integer",
            "email": "string",
            "name": "string",
            **SPENT_FIELDS,
        }
    ],
    "features": [{"feature": "string", "label": "string", **SPENT_FIELDS}],
}
MAX_TOKEN_USAGE_DAYS = 3650
DOCUMENT_ID = AutoSchemaHelper.path_id_field("Inventory document ID", name="document_id")
ORGANIZATION_ID = AutoSchemaHelper.path_id_field("Organization ID", name="organization_id")
MODE_BODY = AutoSchemaHelper.json_body(
    {"mode": "string"}, description=f"- mode: `{PENDING}` (never read, failed or stuck; the default) or `{ALL}`"
)
QUEUED = {202: AutoSchemaHelper.schema_factory({"queued": "integer"})}


def _mode(request) -> str | None:
    """The request's mode (pending by default), or None for one that isn't"""
    mode = body_of(request).get("mode", PENDING)
    return mode if mode in MODES else None


class AgentKnowledgeViewSet(viewsets.ViewSet, OrgMixin):
    """
    The reference library of an organization's agent and its settings. Everything is scoped to the request's organization:
    a source of another organization is as good as missing, and only owners change anything.
    """

    @extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()], responses={200: AutoSchemaHelper.schema_factory(CONFIG_SCHEMA)})
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["GET"], url_path="config")
    @requires_agent()
    def config(self, request):
        """The organization's agent settings, reference library, sizes and reading status"""
        return self._config(request)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {
                "enabled": "boolean",
                "use_reference_library": "boolean",
                "property_questions": "boolean",
                "inventory_questions": "boolean",
                "efficiency_advice": "boolean",
            },
            description="All are optional.\n- enabled: Turns the organization's agent on or off\n"
            "- use_reference_library: Whether answers about properties draw on the reference library\n"
            "- property_questions, inventory_questions, efficiency_advice: Whether members can ask about a property, about "
            "the inventory, and for recommended efficiency measures",
        ),
        responses={200: AutoSchemaHelper.schema_factory(CONFIG_SCHEMA)},
    )
    @config.mapping.put
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @requires_agent()
    def update_config(self, request):
        """Turn the organization's agent, its use of the reference library, or one of its features on or off (owners)"""
        organization = self.get_organization(request, return_obj=True)
        body = body_of(request)
        changes = {}
        for field in ("enabled", "use_reference_library", *OrganizationAgent.FEATURES):
            if field in body:
                if not isinstance(body[field], bool):
                    return error(f"{field} must be true or false.")
                changes[field] = body[field]
        agent = OrganizationAgent.for_organization(organization)
        was_enabled = agent.enabled
        for field, value in changes.items():
            setattr(agent, field, value)
        agent.save(update_fields=[*changes, "updated"])
        if changes.get("enabled") and not was_enabled:
            transaction.on_commit(lambda: queue_pending(organization))
        return self._config(request)

    def _config(self, request) -> JsonResponse:
        organization = self.get_organization(request, return_obj=True)
        return JsonResponse(config_summary(organization, self._access_level_instance(request)))

    @extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()], responses={200: AutoSchemaHelper.schema_factory(QUESTIONS_SCHEMA)})
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["GET"], url_path="questions")
    @requires_agent()
    def questions(self, request):
        """
        The map of questions the agent is built and tested against, in two scopes (the whole portfolio, and one building) by
        topic, with what each needs of the organization's data and whether the organization has it (owners). It describes
        the agent; the agent does not read it to answer.
        """
        organization = self.get_organization(request, return_obj=True)
        return JsonResponse(question_map(organization))

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"keys": ["string"]}, description="Properties:\n- keys: Keys of the defaults to add, from `defaults` of the config"
        ),
        responses={202: AutoSchemaHelper.schema_factory({"queued": [SOURCE_SCHEMA], "skipped": ["string"]})},
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/defaults")
    @requires_agent()
    def add_defaults(self, request):
        """Copy default knowledge (the TKBL catalog, a TRM) into the organization's agent; it is read in the background"""
        keys = body_of(request).get("keys")
        if not isinstance(keys, list) or not keys or len(keys) > MAX_DEFAULT_KEYS or not all(isinstance(key, str) for key in keys):
            return error("keys must list the defaults to add.")
        organization = self.get_organization(request, return_obj=True)
        try:
            created, skipped = add_defaults(organization, keys, request.user)
        except UnknownDefaultError as exc:
            return error(f"There is no default named {str(exc)[:60]!r}.")
        for source in created:
            transaction.on_commit(lambda source=source: queue_sources([source.pk]))
        queued = [source_summary(source) for source in created]
        return JsonResponse({"queued": queued, "skipped": skipped}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.multipart_body(
            {"file": "file", "kind": "string", "name": "string"},
            required=["file"],
            description=f"- file: A manual or export ({', '.join('.' + extension for extension in ALLOWED_EXTENSIONS)})\n"
            "- kind: What it is (default `other`)\n- name: What to call it (default the file's name)",
        ),
        responses={201: AutoSchemaHelper.schema_factory(SOURCE_SCHEMA)},
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/upload", parser_classes=(MultiPartParser, FormParser))
    @requires_agent()
    def upload(self, request):
        """Add a technical reference manual (TRM) or another reference file to the organization's agent; it is read in the background"""
        the_file = request.FILES.get("file")
        if the_file is None:
            return error("Send the file as a multipart form post.")
        extension = extension_of(the_file.name)
        if extension not in ALLOWED_EXTENSIONS:
            return error(f"Upload a {', '.join(ALLOWED_EXTENSIONS)} file.")
        if the_file.size > settings.SEED_AGENT_MAX_UPLOAD_MB * 1024 * 1024:
            return error(f"The file is larger than {settings.SEED_AGENT_MAX_UPLOAD_MB} MB.", status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        if problem := upload_problem(the_file, extension):
            return error(problem)
        kind = AgentKnowledgeSource.KIND_NAMES.get(str(request.data.get("kind", "other")).lower())
        if kind is None:
            return error(f"kind must be one of {', '.join(AgentKnowledgeSource.KIND_NAMES)}.")

        organization = self.get_organization(request, return_obj=True)
        name = str(request.data.get("name") or "").strip()[:255] or the_file.name.rsplit(".", 1)[0][:255]
        source = AgentKnowledgeSource.objects.create(
            organization=organization, name=name, kind=kind, file=the_file, filename=the_file.name[:255], uploaded_by=request.user
        )
        transaction.on_commit(lambda: queue_sources([source.pk]))
        return JsonResponse(source_summary(source), status=status.HTTP_201_CREATED)

    @extend_schema(parameters=[AutoSchemaHelper.query_org_id_field(), SOURCE_ID], responses={204: None})
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["DELETE"], url_path=r"knowledge/(?P<source_id>\d+)")
    @requires_agent()
    def remove_source(self, request, source_id):
        """Remove a source and everything read from it"""
        source = self._source(request, source_id)
        if source is None:
            return error("No such source.", status.HTTP_404_NOT_FOUND)
        source.delete()  # its file goes once the deletion commits (seed.models.agent.delete_source_file)
        return HttpResponse(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), SOURCE_ID],
        request=None,
        responses={202: AutoSchemaHelper.schema_factory(SOURCE_SCHEMA)},
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/(?P<source_id>\d+)/reindex")
    @requires_agent()
    def reindex_source(self, request, source_id):
        """Read a source again, for example after the embedding model changed"""
        source = self._source(request, source_id)
        if source is None:
            return error("No such source.", status.HTTP_404_NOT_FOUND)
        # Not while it is queued or being read, as that read would end without marking it as read
        if sources_to_read(ALL, organization=source.organization).filter(pk=source.pk).update(indexed_at=None, index_error=""):
            source.refresh_from_db()
        transaction.on_commit(lambda: queue_sources([source.pk]))
        return JsonResponse(source_summary(source), status=status.HTTP_202_ACCEPTED)

    @extend_schema(responses={200: AutoSchemaHelper.schema_factory(ADMIN_USAGE_SCHEMA)})
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["GET"], url_path=r"admin/usage")
    @requires_agent()
    def usage(self, request):
        """How much each organization's agent can read (counts only), for superusers"""
        return JsonResponse(admin_usage())

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_integer_field(
                "days", False, f"Only count the last this many days (1 to {MAX_TOKEN_USAGE_DAYS}); all time if left out"
            )
        ],
        responses={200: AutoSchemaHelper.schema_factory(TOKEN_USAGE_SCHEMA)},
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["GET"], url_path=r"admin/token_usage")
    @requires_agent()
    def tokens(self, request):
        """
        The tokens the agent has spent, by organization and by user, for superusers: who asked and how much it cost, never
        what was asked
        """
        days = None
        if request.query_params.get("days"):
            try:
                days = int(request.query_params["days"])
            except ValueError:
                days = 0
            if not 1 <= days <= MAX_TOKEN_USAGE_DAYS:
                return error(f"days must be a whole number from 1 to {MAX_TOKEN_USAGE_DAYS}.")
        return JsonResponse(token_usage(days))

    @extend_schema(
        operation_id="v4_agent_documents_reindex_all",
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=MODE_BODY,
        responses=QUEUED,
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"documents/reindex")
    @requires_agent()
    def reindex_documents(self, request):
        """
        Read the documents and BuildingSync or HPXML files of the buildings the owner may see: the unread, failed or stuck ones,
        or all of them
        """
        if (mode := _mode(request)) is None:
            return error(f"mode must be {PENDING} or {ALL}.")
        organization = self.get_organization(request, return_obj=True)
        scope = {"organization": organization, "access_level_instance": self._access_level_instance(request)}
        queued = queue_documents(documents_to_read(mode, **scope).values_list("pk", flat=True))
        queued += queue_building_files(building_files_to_read(mode, **scope).values_list("pk", flat=True))
        return JsonResponse({"queued": queued}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        operation_id="v4_agent_document_reindex",
        parameters=[AutoSchemaHelper.query_org_id_field(), DOCUMENT_ID],
        request=AutoSchemaHelper.json_body(
            {"source": "string"}, description="- source: `document` (the default) or `building_file` (a BuildingSync or HPXML file)"
        ),
        responses=QUEUED,
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"documents/(?P<document_id>\d+)/reindex")
    @requires_agent()
    def reindex_document(self, request, document_id):
        """Read one document, or BuildingSync or HPXML file, again, e.g., one that failed"""
        organization = self.get_organization(request, return_obj=True)
        access_level_instance = self._access_level_instance(request)
        if body_of(request).get("source", "document") == "building_file":
            scope = building_files_in_access_level(BuildingFile.objects.all(), organization, access_level_instance)
            building_file = scope.filter(pk=document_id).first()
            if building_file is None:
                return error("No such document.", status.HTTP_404_NOT_FOUND)
            if building_file.file_type not in XML_FILE_TYPES:
                return error("The agent does not read this type of document.")
            return JsonResponse({"queued": queue_building_files([building_file.pk])}, status=status.HTTP_202_ACCEPTED)
        document = in_access_level(InventoryDocument.objects.all(), organization, access_level_instance).filter(pk=document_id).first()
        if document is None:
            return error("No such document.", status.HTTP_404_NOT_FOUND)
        if not is_supported(document):
            return error("The agent does not read this type of document.")
        return JsonResponse({"queued": queue_documents([document.pk])}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        operation_id="v4_agent_knowledge_reindex_all",
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=MODE_BODY,
        responses=QUEUED,
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/reindex")
    @requires_agent()
    def reindex_library(self, request):
        """Read the reference library: the unread, failed or stuck sources, or all of them"""
        if (mode := _mode(request)) is None:
            return error(f"mode must be {PENDING} or {ALL}.")
        sources = sources_to_read(mode, organization=self.get_organization(request, return_obj=True))
        return JsonResponse({"queued": queue_sources(sources.values_list("pk", flat=True))}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "settings": [{"name": "string", "value": "string"}],
                    "llm": {
                        "reachable": "boolean",
                        "chat_model": "string",
                        "embedding_model": "string",
                        "semantic_search": "boolean",
                        "location": "string",
                        "embedding_id": "string",
                        "error": "string",
                    },
                    "embeddings": {"current": "integer", "other_model": "integer", "missing": "integer"},
                }
            )
        }
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["GET"], url_path=r"admin/config")
    @requires_agent()
    def admin_config(self, request):
        """The server's agent settings (the API key only as set or not), its model server, and its embedded passages"""
        return JsonResponse(server_config())

    @extend_schema(
        request=None,
        responses={
            200: AutoSchemaHelper.schema_factory({"steps": [{"step": "string", "ok": "boolean", "seconds": "number", "detail": "string"}]})
        },
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["POST"], url_path=r"admin/test")
    @requires_agent()
    def admin_test(self, request):
        """Try the model server: list its models, embed a short text, and ask for a short reply (spends a few tokens)"""
        return JsonResponse({"steps": test_connection()})

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {"mode": "string", "documents": "boolean", "knowledge": "boolean"},
            description=f"- mode: `{PENDING}` (default) or `{ALL}`\n- documents, knowledge: what to read (both by default)",
        ),
        responses={202: AutoSchemaHelper.schema_factory({"documents": "integer", "knowledge": "integer"})},
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["POST"], url_path=r"admin/reindex")
    @requires_agent()
    def admin_reindex(self, request):
        """Read every organization's documents and reference files (the unread ones, or all after changing the embedding model)"""
        if (mode := _mode(request)) is None:
            return error(f"mode must be {PENDING} or {ALL}.")
        return self._queue_all(request, mode, organization=None)

    @extend_schema(
        parameters=[ORGANIZATION_ID],
        request=AutoSchemaHelper.json_body(
            {"admin_disabled": "boolean", "monthly_token_budget": "integer"},
            description="Both are optional.\n- admin_disabled: Switch the organization's agent off, whatever its owner sets\n"
            "- monthly_token_budget: Tokens it may spend each calendar month, or null for no limit",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "enabled": "boolean",
                    "admin_disabled": "boolean",
                    "budget": {"budget": "integer", "spent": "integer", "share": "number", "warning": "boolean", "exhausted": "boolean"},
                }
            )
        },
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["POST"], url_path=r"admin/organizations/(?P<organization_id>\d+)")
    @requires_agent()
    def admin_organization(self, request, organization_id):
        """Switch an organization's agent off for its owner too, or allow it again, or set its monthly token budget"""
        organization = Organization.objects.filter(pk=organization_id).first()
        if organization is None:
            return error("No such organization.", status.HTTP_404_NOT_FOUND)
        body = body_of(request)
        changes = {}
        if "admin_disabled" in body:
            if not isinstance(body["admin_disabled"], bool):
                return error("admin_disabled must be true or false.")
            changes["admin_disabled"] = body["admin_disabled"]
        if "monthly_token_budget" in body:
            budget = body["monthly_token_budget"]
            if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or budget < 0):
                return error("monthly_token_budget must be a whole number of tokens, or null for no limit.")
            changes["monthly_token_budget"] = budget
        if not changes:
            return error("Send admin_disabled or monthly_token_budget.")
        agent = OrganizationAgent.for_organization(organization)
        was_on = agent.is_on
        for field, value in changes.items():
            setattr(agent, field, value)
        agent.save(update_fields=[*changes, "updated"])
        if agent.is_on and not was_on:
            transaction.on_commit(lambda: queue_pending(organization))
        return JsonResponse({"enabled": agent.enabled, "admin_disabled": agent.admin_disabled, "budget": budget_status(agent)})

    @extend_schema(
        parameters=[ORGANIZATION_ID],
        request=AutoSchemaHelper.json_body(
            {"mode": "string", "documents": "boolean", "knowledge": "boolean"},
            description=f"- mode: `{PENDING}` (default) or `{ALL}`\n- documents, knowledge: what to read (both by default)",
        ),
        responses={202: AutoSchemaHelper.schema_factory({"documents": "integer", "knowledge": "integer"})},
    )
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["POST"], url_path=r"admin/organizations/(?P<organization_id>\d+)/reindex")
    @requires_agent()
    def admin_organization_reindex(self, request, organization_id):
        """Read one organization's documents and reference files"""
        organization = Organization.objects.filter(pk=organization_id).first()
        if organization is None:
            return error("No such organization.", status.HTTP_404_NOT_FOUND)
        if (mode := _mode(request)) is None:
            return error(f"mode must be {PENDING} or {ALL}.")
        return self._queue_all(request, mode, organization=organization)

    def _queue_all(self, request, mode: str, organization) -> JsonResponse:
        body = body_of(request)
        queued = {"documents": 0, "knowledge": 0}
        if body.get("documents", True) is not False:
            queued["documents"] = queue_documents(documents_to_read(mode, organization=organization).values_list("pk", flat=True))
            queued["documents"] += queue_building_files(
                building_files_to_read(mode, organization=organization).values_list("pk", flat=True)
            )
        if body.get("knowledge", True) is not False:
            queued["knowledge"] = queue_sources(sources_to_read(mode, organization=organization).values_list("pk", flat=True))
        return JsonResponse(queued, status=status.HTTP_202_ACCEPTED)

    def _access_level_instance(self, request) -> AccessLevelInstance:
        organization = self.get_organization(request, return_obj=True)
        return AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)

    def _source(self, request, source_id) -> AgentKnowledgeSource | None:
        """The knowledge source, only if it belongs to the request's organization"""
        organization = self.get_organization(request, return_obj=True)
        return AgentKnowledgeSource.objects.filter(pk=source_id, organization=organization).select_related("organization").first()
