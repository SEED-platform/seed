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

from seed.agent.knowledge import ALLOWED_EXTENSIONS, UnknownDefaultError, add_defaults
from seed.agent.tasks import index_knowledge_source, queue_pending, run_in_background
from seed.agent.usage import admin_usage, config_summary, source_summary, token_usage
from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import AgentKnowledgeSource, OrganizationAgent
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.views.v4.agent import body_of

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
    "agent": {"enabled": "boolean", "use_reference_library": "boolean"},
    "knowledge": {"sources": [SOURCE_SCHEMA], "totals": {"sources": "integer", **USAGE_FIELDS}},
    "defaults": [{"key": "string", "name": "string", "kind": "string", "description": "string", "added": "boolean"}],
    "documents": {"documents": "integer", **USAGE_FIELDS},
}
ADMIN_USAGE_SCHEMA = {
    "organizations": [
        {
            "id": "integer",
            "name": "string",
            "parent_org_id": "integer",
            "agent_enabled": "boolean",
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


def _error(message: str, code: int = status.HTTP_400_BAD_REQUEST) -> JsonResponse:
    return JsonResponse({"status": "error", "message": message}, status=code)


class AgentKnowledgeViewSet(viewsets.ViewSet, OrgMixin):
    """
    The reference library of an organization's agent and its settings. Everything is scoped to the request's organization:
    a source of another organization is as good as missing, and only owners change anything.
    """

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"enabled": "boolean", "use_reference_library": "boolean"},
            description="PUT only; both are optional.\n- enabled: Turns the organization's agent on or off\n"
            "- use_reference_library: Whether answers about properties draw on the reference library",
        ),
        responses={200: AutoSchemaHelper.schema_factory(CONFIG_SCHEMA)},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["GET", "PUT"], url_path="config")
    def config(self, request):
        """The organization's agent settings, reference library and sizes (GET); change its switches (PUT, owners)"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        organization = self.get_organization(request, return_obj=True)
        if request.method == "PUT":
            if denied := self._require_owner(request):
                return denied
            body = body_of(request)
            changes = {}
            for field in ("enabled", "use_reference_library"):
                if field in body:
                    if not isinstance(body[field], bool):
                        return _error(f"{field} must be true or false.")
                    changes[field] = body[field]
            agent = OrganizationAgent.for_organization(organization)
            was_enabled = agent.enabled
            for field, value in changes.items():
                setattr(agent, field, value)
            agent.save(update_fields=[*changes, "updated"])
            if changes.get("enabled") and not was_enabled:
                transaction.on_commit(lambda: queue_pending(organization))
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)
        return JsonResponse(config_summary(organization, access_level_instance))

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"keys": ["string"]}, description="Properties:\n- keys: Keys of the defaults to add, from `defaults` of the config"
        ),
        responses={202: AutoSchemaHelper.schema_factory({"queued": [SOURCE_SCHEMA], "skipped": ["string"]})},
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/defaults")
    def add_defaults(self, request):
        """Copy default knowledge (the TKBL catalog, a TRM) into the organization's agent; it is read in the background"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        keys = body_of(request).get("keys")
        if not isinstance(keys, list) or not keys or len(keys) > MAX_DEFAULT_KEYS or not all(isinstance(key, str) for key in keys):
            return _error("keys must list the defaults to add.")
        organization = self.get_organization(request, return_obj=True)
        try:
            created, skipped = add_defaults(organization, keys, request.user)
        except UnknownDefaultError as exc:
            return _error(f"There is no default named {str(exc)[:60]!r}.")
        for source in created:
            transaction.on_commit(lambda source=source: run_in_background(index_knowledge_source, source.pk))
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
    def upload(self, request):
        """Add a technical reference manual (TRM) or another reference file to the organization's agent; it is read in the background"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        the_file = request.FILES.get("file")
        if the_file is None:
            return _error("Send the file as a multipart form post.")
        extension = the_file.name.rsplit(".", 1)[-1].lower() if "." in the_file.name else ""
        if extension not in ALLOWED_EXTENSIONS:
            return _error(f"Upload a {', '.join(ALLOWED_EXTENSIONS)} file.")
        if the_file.size > settings.SEED_AGENT_MAX_UPLOAD_MB * 1024 * 1024:
            return _error(f"The file is larger than {settings.SEED_AGENT_MAX_UPLOAD_MB} MB.", status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        kind = AgentKnowledgeSource.KIND_NAMES.get(str(request.data.get("kind", "other")).lower())
        if kind is None:
            return _error(f"kind must be one of {', '.join(AgentKnowledgeSource.KIND_NAMES)}.")

        organization = self.get_organization(request, return_obj=True)
        name = str(request.data.get("name") or "").strip()[:255] or the_file.name.rsplit(".", 1)[0][:255]
        source = AgentKnowledgeSource.objects.create(
            organization=organization, name=name, kind=kind, file=the_file, filename=the_file.name[:255], uploaded_by=request.user
        )
        transaction.on_commit(lambda: run_in_background(index_knowledge_source, source.pk))
        return JsonResponse(source_summary(source), status=status.HTTP_201_CREATED)

    @extend_schema(parameters=[AutoSchemaHelper.query_org_id_field(), SOURCE_ID], responses={204: None})
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["DELETE"], url_path=r"knowledge/(?P<source_id>\d+)")
    def remove_source(self, request, source_id):
        """Remove a source and everything read from it"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        source = self._source(request, source_id)
        if source is None:
            return _error("No such source.", status.HTTP_404_NOT_FOUND)
        if source.file:
            source.file.delete(save=False)
        source.delete()
        return HttpResponse(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), SOURCE_ID],
        request=None,
        responses={202: AutoSchemaHelper.schema_factory(SOURCE_SCHEMA)},
    )
    @method_decorator([api_endpoint, has_perm("requires_owner")])
    @action(detail=False, methods=["POST"], url_path=r"knowledge/(?P<source_id>\d+)/reindex")
    def reindex_source(self, request, source_id):
        """Read a source again, for example after the embedding model changed"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        source = self._source(request, source_id)
        if source is None:
            return _error("No such source.", status.HTTP_404_NOT_FOUND)
        source.indexed_at = None
        source.index_error = ""
        source.save(update_fields=["indexed_at", "index_error"])
        transaction.on_commit(lambda: run_in_background(index_knowledge_source, source.pk))
        return JsonResponse(source_summary(source), status=status.HTTP_202_ACCEPTED)

    @extend_schema(responses={200: AutoSchemaHelper.schema_factory(ADMIN_USAGE_SCHEMA)})
    @method_decorator([api_endpoint, has_perm("requires_superuser", requires_org=False)])
    @action(detail=False, methods=["GET"], url_path=r"admin/usage")
    def usage(self, request):
        """How much each organization's agent can read (counts only), for superusers"""
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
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
    def tokens(self, request):
        """
        The tokens the agent has spent, by organization and by user, for superusers: who asked and how much it cost, never
        what was asked
        """
        if not settings.SEED_AGENT_ENABLED:
            return self._disabled()
        days = None
        if request.query_params.get("days"):
            try:
                days = int(request.query_params["days"])
            except ValueError:
                days = 0
            if not 1 <= days <= MAX_TOKEN_USAGE_DAYS:
                return _error(f"days must be a whole number from 1 to {MAX_TOKEN_USAGE_DAYS}.")
        return JsonResponse(token_usage(days))

    @staticmethod
    def _disabled() -> JsonResponse:
        return _error("The SEED Agent is not enabled on this server.", status.HTTP_404_NOT_FOUND)

    def _require_owner(self, request):
        """None if the user owns the organization, else the response that says no"""
        return has_perm("requires_owner")(lambda *_args, **_kwargs: None)(request)

    def _source(self, request, source_id) -> AgentKnowledgeSource | None:
        """The knowledge source, only if it belongs to the request's organization"""
        organization = self.get_organization(request, return_obj=True)
        return AgentKnowledgeSource.objects.filter(pk=source_id, organization=organization).select_related("organization").first()
