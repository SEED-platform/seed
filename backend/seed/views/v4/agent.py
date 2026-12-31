"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import asyncio
import csv
import hashlib
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.db.models import Count
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action

from seed.agent import coverage, reports
from seed.agent.advisor import Advisor
from seed.agent.columns import property_columns
from seed.agent.documents import building_file_state, document_state
from seed.agent.indexing import ALL, building_files_to_read, documents_to_read, queue_building_files, queue_documents
from seed.agent.limits import AgentRateThrottle, acquire_stream, hold_stream, release_stream
from seed.agent.list_scope import ListError, ListScope
from seed.agent.llm import AgentLLM, AgentLLMError
from seed.agent.metering import UsageMeter
from seed.agent.org_agent import OrgAgent, scoped_views
from seed.agent.property_agent import PropertyAgent
from seed.lib.superperms.orgs.decorators import has_hierarchy_access, has_perm, requires_owner
from seed.lib.superperms.orgs.models import AccessLevelInstance, OrganizationUser
from seed.models import AgentUsage, Cycle, OrganizationAgent, PropertyView
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.views.v4.agent_helpers import body_of, error, requires_agent

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 1000
PROPERTY_VIEW_ID = AutoSchemaHelper.path_id_field("Property view ID", name="property_view_id")
STREAM_RESPONSE = OpenApiResponse(
    description="Newline-delimited JSON events: status, sources, token, result, report, chart, suggestions, advisor, done, or error"
)
HISTORY_FIELD = {"history": [{"role": "string", "content": "string"}]}


async def _lines_in_one_thread(lines: Generator[str]) -> AsyncIterator[str]:
    """
    Serve a blocking generator under ASGI without blocking the event loop. Every step runs in one thread of its own, so the
    generator's database connection is used by that thread alone and is closed with it.
    """
    loop = asyncio.get_running_loop()
    executor = ThreadPoolExecutor(max_workers=1)
    done = object()

    def close() -> None:
        lines.close()
        connections.close_all()

    try:
        while (line := await loop.run_in_executor(executor, next, lines, done)) is not done:
            yield line
    finally:
        await loop.run_in_executor(executor, close)
        executor.shutdown(wait=False)


class _StreamResponse(StreamingHttpResponse):
    """Runs `on_close` when the response closes, also when the client left before the stream started"""

    def __init__(self, *args, on_close: Callable[[], None] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_close = on_close

    def close(self):
        try:
            super().close()
        finally:
            if self._on_close:
                on_close, self._on_close = self._on_close, None
                on_close()


def ndjson_response(request, events: Iterator[dict], on_close: Callable[[], None] | None = None) -> StreamingHttpResponse:
    """Stream events as newline-delimited JSON; each is flushed as it happens so the UI can show progress and tokens"""
    lines = (json.dumps(event, default=str) + "\n" for event in events)
    # ASGI requests carry a scope; WSGI ones (runserver) are served by iterating in the request's own thread
    is_asgi = hasattr(getattr(request, "_request", request), "scope")
    response = _StreamResponse(_lines_in_one_thread(lines) if is_asgi else lines, content_type="application/x-ndjson", on_close=on_close)
    response["Cache-Control"] = "no-cache, no-store"
    response["X-Accel-Buffering"] = "no"
    return response


def metered(meter: UsageMeter, events: Iterator[dict]) -> Generator[dict]:
    """Pass the events on, and record the tokens they spent when they end: also when the reader stops early"""
    try:
        yield from events
    finally:
        meter.record()


def _question_and_history(request) -> tuple[str | None, list]:
    body = body_of(request)
    question = body.get("question")
    history = body.get("history")
    if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS:
        return None, []
    return question, history if isinstance(history, list) else []


NOT_AVAILABLE = "The SEED Agent is not available right now. An organization owner can see why on the Agent Documents page."


def _cycle_of(body, organization) -> Cycle | None:
    """The cycle a request names, if it is one of the organization's"""
    try:
        return Cycle.objects.get(pk=int(body.get("cycle_id") or 0), organization_id=organization.id)
    except (Cycle.DoesNotExist, TypeError, ValueError):
        return None


def cached_llm_status() -> tuple[dict | None, str | None]:
    """
    (what the model server offers, or None if the agent can't use it; the problem, or None), asked at most every
    SEED_AGENT_STATUS_CACHE_SECONDS
    """
    # the URL can hold credentials, so the key is a hash of it and the models
    server = f"{settings.SEED_AGENT_LLM_URL}|{settings.SEED_AGENT_CHAT_MODEL}|{settings.SEED_AGENT_EMBED_MODEL}"
    key = "seed_agent_status:" + hashlib.sha256(server.encode()).hexdigest()

    def ask() -> tuple[dict | None, str | None]:
        try:
            llm = AgentLLM()
        except AgentLLMError as exc:
            return None, str(exc)
        info = llm.status()
        problem = info.pop("error")
        info["location"] = "local" if llm.is_local else "remote"
        return info, problem

    seconds = settings.SEED_AGENT_STATUS_CACHE_SECONDS
    found = cache.get(key) if seconds else None
    if found is None:
        found = ask()
        if seconds:
            cache.set(key, found, seconds)
    return found


def sees_setup(user, organization) -> bool:
    """Superusers and the organization's owners, who are told what is wrong with the server's setup"""
    if user.is_superuser:
        return True
    org_user = OrganizationUser.objects.filter(user=user, organization=organization).select_related("organization").first()
    return org_user is not None and requires_owner(org_user)


class AgentViewSet(viewsets.ViewSet, OrgMixin):
    """Questions to the SEED Agent: about one property's documents, or about the buildings of an inventory"""

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "server_enabled": "boolean",
                    "enabled": "boolean",
                    "features": {"property_questions": "boolean", "inventory_questions": "boolean", "efficiency_advice": "boolean"},
                    "llm": {
                        "reachable": "boolean",
                        "chat_model": "string",
                        "embedding_model": "string",
                        "semantic_search": "boolean",
                        "location": "string",
                    },
                    "message": "string",
                }
            )
        },
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["GET"], url_path="status")
    def agent_status(self, request):
        """
        Whether the agent is on for the organization, and what the model server offers. `server_enabled` is false when the
        SEED server itself has not been set up for the agent (nothing else works then); `enabled` is false too when the
        organization's owner switched it off. `features` says which parts the owner left on.
        """
        server_enabled = settings.SEED_AGENT_ENABLED
        if not self._available(request):
            message = "The SEED Agent is not set up on this server."
            if server_enabled:
                agent = OrganizationAgent.for_organization(self.get_organization(request, return_obj=True))
                message = "A SEED administrator switched the SEED Agent off." if agent.admin_disabled else "The SEED Agent is not enabled."
            return JsonResponse({"server_enabled": server_enabled, "enabled": False, "features": None, "llm": None, "message": message})
        organization = self.get_organization(request, return_obj=True)
        on = {"server_enabled": server_enabled, "enabled": True, "features": OrganizationAgent.for_organization(organization).features()}
        info, problem = cached_llm_status()
        # How the server is set up (a refused host, an unreachable URL) is for those who can do something about it
        if problem and not sees_setup(request.user, organization):
            problem = NOT_AVAILABLE
        return JsonResponse({**on, "llm": info, "message": problem})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "documents": [
                        {
                            "id": "integer",
                            "filename": "string",
                            "file_type": "string",
                            "created": "string",
                            "status": "string",
                            "chunk_count": "integer",
                            "indexed_at": "string",
                            "error": "string",
                            "source": "string",
                            "category": "string",
                            "file": "string",
                        }
                    ]
                }
            )
        },
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(detail=False, methods=["GET"], url_path=r"property_views/(?P<property_view_id>\d+)/documents")
    @requires_agent(organization=True)
    def documents(self, request, property_view_id):
        """
        The documents uploaded for a property and the BuildingSync or HPXML files of the view (`source`: document or
        building_file), and whether the agent has read them. `file` is where to get one, from the media endpoint, which checks
        who may.
        """
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return error("No such property.", status.HTTP_404_NOT_FOUND)
        documents = property_view.property.inventory_documents.annotate(chunk_count=Count("chunks")).order_by("-created", "-id")
        listed = []
        for document in documents:
            reading, problem = document_state(document)
            listed.append(
                {
                    "id": document.id,
                    "filename": document.filename,
                    "file_type": document.get_file_type_display(),
                    "category": document.get_category_display(),
                    "created": document.created,
                    "status": reading,
                    "chunk_count": document.chunk_count,
                    "indexed_at": document.indexed_at,
                    "error": problem or None,
                    "source": "document",
                    "file": document.file.url if document.file else None,
                }
            )
        files = property_view.state.building_files.annotate(chunk_count=Count("chunks")).order_by("-created", "-id")
        for building_file in files:
            reading, problem = building_file_state(building_file)
            listed.append(
                {
                    "id": building_file.id,
                    "filename": os.path.basename(building_file.filename),
                    "file_type": building_file.get_file_type_display(),
                    "created": building_file.created,
                    "status": reading,
                    "chunk_count": building_file.chunk_count,
                    "indexed_at": building_file.indexed_at,
                    "error": problem or None,
                    "source": "building_file",
                    "file": building_file.file.url if building_file.file else None,
                }
            )
        return JsonResponse({"documents": listed})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        request=None,
        responses={202: AutoSchemaHelper.schema_factory({"queued": "integer"})},
    )
    @method_decorator([api_endpoint, has_perm("can_modify_data"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(detail=False, methods=["POST"], url_path=r"property_views/(?P<property_view_id>\d+)/documents/reindex")
    @requires_agent(organization=True)
    def reindex(self, request, property_view_id):
        """Have the agent read a property's documents, and the view's BuildingSync and HPXML files, again"""
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return error("No such property.", status.HTTP_404_NOT_FOUND)
        # Documents being read already are left to finish
        queued = queue_documents(documents_to_read(ALL, properties=[property_view.property]).values_list("pk", flat=True))
        queued += queue_building_files(building_files_to_read(ALL, states=[property_view.state]).values_list("pk", flat=True))
        return JsonResponse({"queued": queued}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        request=AutoSchemaHelper.json_body(
            {"question": "string", "suggest": "boolean", **HISTORY_FIELD},
            description="Properties:\n- question: What to ask about the property (up to 1000 characters)\n"
            "- suggest: Send a `suggestions` event of questions to ask next after the `done` event (one more model call); "
            "on unless false\n"
            "- history: Earlier messages of the conversation, as {role: user or assistant, content}",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(detail=False, methods=["POST"], url_path=r"property_views/(?P<property_view_id>\d+)/ask", throttle_classes=[AgentRateThrottle])
    @requires_agent(organization=True, feature="property_questions")
    def ask_property(self, request, property_view_id):
        """Ask a question about a property; answers come from its record and uploaded documents, with citations"""
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return error("No such property.", status.HTTP_404_NOT_FOUND)
        question, history = _question_and_history(request)
        if question is None:
            return error(f"Ask a question of up to {MAX_QUESTION_CHARS} characters.")
        logger.info("SEED Agent property question: user=%s property_view=%s", request.user.pk, property_view.pk)
        meter = self._meter(request, AgentUsage.PROPERTY_QUESTION)
        suggest = body_of(request).get("suggest") is not False
        events = PropertyAgent(meter=meter).ask(
            property_view, question, history, suggest=suggest, access_level_instance=self._access_level_instance(request)
        )
        return self._stream(request, meter, events)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        request=AutoSchemaHelper.json_body(
            {"detail": "boolean", "suggest": "boolean"},
            description="Properties:\n- detail: true for the technical version, which details everything the reference "
            "manuals give for each measure and ends with an action plan (default false)\n"
            "- suggest: Send a `suggestions` event of questions to ask next after the `done` event (one more model call); "
            "on unless false",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(
        detail=False, methods=["POST"], url_path=r"property_views/(?P<property_view_id>\d+)/advise", throttle_classes=[AgentRateThrottle]
    )
    @requires_agent(organization=True, feature="efficiency_advice")
    def advise_property(self, request, property_view_id):
        """Recommend energy efficiency measures for a property, from its systems, the ESTCP TKBL and the reference library"""
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return error("No such property.", status.HTTP_404_NOT_FOUND)
        detail = body_of(request).get("detail") is True
        logger.info("SEED Agent advisor: user=%s property_view=%s detail=%s", request.user.pk, property_view.pk, detail)
        meter = self._meter(request, AgentUsage.ADVICE)
        suggest = body_of(request).get("suggest") is not False
        events = Advisor(meter=meter).advise(
            property_view, detail=detail, suggest=suggest, access_level_instance=self._access_level_instance(request)
        )
        return self._stream(request, meter, events)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {
                "question": "string",
                "cycle_id": "integer",
                "inventory_type": "string",
                "suggest": "boolean",
                "list": {"filters": "object", "include_view_ids": ["integer"], "exclude_view_ids": ["integer"]},
                **HISTORY_FIELD,
            },
            description="Properties:\n- question: What to ask about the buildings (up to 1000 characters)\n"
            "- cycle_id: The cycle whose buildings are searched\n- inventory_type: Only `properties` is supported\n"
            "- suggest: Send a `suggestions` event of questions to ask next after the `done` event (one more model call)\n"
            "- list: Ask about only the buildings of the inventory list: its AG Grid `filters` (as the list sends them), and the "
            "buildings it keeps (`include_view_ids`) or leaves out (`exclude_view_ids`); leave out for every building the user can see\n"
            "- history: Earlier messages of the conversation, as {role: user or assistant, content}",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["POST"], url_path=r"inventory/ask", throttle_classes=[AgentRateThrottle])
    @requires_agent(organization=True, feature="inventory_questions")
    def ask_inventory(self, request):
        """Ask which buildings match a description; the answer is a summary and a filter of the inventory grid"""
        body = body_of(request)
        if body.get("inventory_type", "properties") != "properties":
            return error("Only properties can be asked about.")
        question, history = _question_and_history(request)
        if question is None:
            return error(f"Ask a question of up to {MAX_QUESTION_CHARS} characters.")

        organization = self.get_organization(request, return_obj=True)
        cycle = _cycle_of(body, organization)
        if cycle is None:
            return error("No such cycle.", status.HTTP_404_NOT_FOUND)
        try:
            in_list = ListScope.parse(body.get("list"))
        except ListError as exc:
            return error(str(exc))
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)
        logger.info(
            "SEED Agent inventory question: user=%s organization=%s cycle=%s in_list=%s",
            request.user.pk,
            organization.pk,
            cycle.pk,
            in_list is not None,
        )
        meter = UsageMeter(organization.id, request.user.pk, AgentUsage.INVENTORY_QUESTION)
        events = OrgAgent(meter=meter).ask(
            organization, access_level_instance, cycle, question, history, suggest=body.get("suggest") is True, in_list=in_list
        )
        return self._stream(request, meter, events)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", True, "The cycle whose buildings are looked at"),
        ],
        responses={200: AutoSchemaHelper.schema_factory({"questions": ["string"]})},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["GET"], url_path=r"inventory/examples")
    @requires_agent(organization=True, feature="inventory_questions")
    def inventory_examples(self, request):
        """
        Questions to try, among those the agent answers, that the buildings of the cycle that the user may see have the data
        for: none about energy use when few buildings have meter readings, none about boilers when no record mentions them
        """
        organization = self.get_organization(request, return_obj=True)
        cycle = _cycle_of(request.query_params, organization)
        if cycle is None:
            return error("No such cycle.", status.HTTP_404_NOT_FOUND)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)
        insight = coverage.insight_of(organization, access_level_instance, cycle, property_columns(organization.id))
        return JsonResponse({"questions": coverage.starters(insight)})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"cycle_id": "integer", "field": "string", "sets": [{"basis": ["string"], "values": ["string"]}], "view_ids": ["integer"]},
            description="What an inconsistencies report holds in its `export`, with the report's `cycle_id`:\n"
            "- cycle_id: The cycle of the report\n- field: The id of the text field\n"
            "- sets: Sets of values written differently, each with the value to keep first\n"
            "- view_ids: The buildings of a report that conditions narrowed; leave out for every building the user can see",
        ),
        responses={200: OpenApiResponse(description="A CSV file with a row for each building that has a value of a set")},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["POST"], url_path=r"inventory/export_inconsistencies")
    @requires_agent(organization=True, feature="inventory_questions")
    def export_inconsistencies(self, request):
        """The buildings that have the values of an inconsistencies report, as a CSV to fix them by, in SEED or by importing it"""
        body = body_of(request)
        organization = self.get_organization(request, return_obj=True)
        cycle = _cycle_of(body, organization)
        if cycle is None:
            return error("No such cycle.", status.HTTP_404_NOT_FOUND)
        columns = property_columns(organization.id)
        try:
            export = reports.parse_export(body, columns)
        except ValueError as exc:
            return error(str(exc))

        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)
        header, rows = reports.export_table(scoped_views(organization, access_level_instance, cycle), organization, export, columns)
        logger.info(
            "SEED Agent inconsistencies export: user=%s organization=%s cycle=%s rows=%s",
            request.user.pk,
            organization.pk,
            cycle.pk,
            len(rows),
        )
        name = re.sub(r"[^a-z0-9]+", "-", export.column["display_name"].lower()).strip("-") or "field"
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{name}-inconsistencies.csv"'
        writer = csv.writer(response)
        writer.writerow(header)
        writer.writerows(rows)
        return response

    def _stream(self, request, meter: UsageMeter, events: Generator[dict]):
        """The events as a streamed response, holding one of the organization's stream slots until it closes"""
        organization_id = meter.organization_id
        slot = acquire_stream(organization_id)
        if slot is None:
            events.close()
            return error(
                "The SEED Agent is busy with other questions in this organization. Try again shortly.", status.HTTP_429_TOO_MANY_REQUESTS
            )
        return ndjson_response(request, hold_stream(slot, metered(meter, events)), on_close=lambda: release_stream(slot))

    def _meter(self, request, feature: str) -> UsageMeter:
        """What counts the tokens of a question the request's user asks in the request's organization"""
        return UsageMeter(self.get_organization(request, return_obj=True).id, request.user.pk, feature)

    def _available(self, request) -> bool:
        """Whether the agent is on for the request's organization: on for the server, and not switched off by its owner"""
        return OrganizationAgent.is_available(self.get_organization(request, return_obj=True))

    def _access_level_instance(self, request) -> AccessLevelInstance:
        """The user's, within the request's organization"""
        organization_id = self.get_organization(request)
        return AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization_id)

    def _property_view(self, request, property_view_id) -> PropertyView | None:
        """The property view, if it belongs to the request's organization"""
        organization = self.get_organization(request, return_obj=True)
        return (
            PropertyView.objects.select_related("property__organization", "state", "cycle")
            .filter(pk=property_view_id, property__organization_id=organization.id)
            .first()
        )
