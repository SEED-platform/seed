"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Generator, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import connections
from django.db.models import Count
from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action

from seed.agent.advisor import Advisor
from seed.agent.documents import document_state
from seed.agent.indexing import ALL, documents_to_read, queue_documents
from seed.agent.limits import AgentRateThrottle, acquire_stream, release_stream
from seed.agent.llm import AgentLLM, AgentLLMError
from seed.agent.metering import UsageMeter
from seed.agent.org_agent import OrgAgent
from seed.agent.property_agent import PropertyAgent
from seed.lib.superperms.orgs.decorators import has_hierarchy_access, has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import AgentUsage, Cycle, OrganizationAgent, PropertyView
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 1000
PROPERTY_VIEW_ID = AutoSchemaHelper.path_id_field("Property view ID", name="property_view_id")
STREAM_RESPONSE = OpenApiResponse(description="Newline-delimited JSON events: status, sources, token, result, advisor, done, or error")
HISTORY_FIELD = {"history": [{"role": "string", "content": "string"}]}


def _error(message: str, code: int = status.HTTP_400_BAD_REQUEST) -> JsonResponse:
    return JsonResponse({"status": "error", "message": message}, status=code)


def _disabled() -> JsonResponse:
    return _error("The SEED Agent is not enabled on this server.", status.HTTP_404_NOT_FOUND)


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


def body_of(request) -> Mapping:
    """The request's JSON object or form, or an empty one for any other body (a list, say), so a wrong body is a 400, not a 500"""
    return request.data if isinstance(request.data, Mapping) else {}


def _question_and_history(request) -> tuple[str | None, list]:
    body = body_of(request)
    question = body.get("question")
    history = body.get("history")
    if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS:
        return None, []
    return question, history if isinstance(history, list) else []


class AgentViewSet(viewsets.ViewSet, OrgMixin):
    """Questions to the SEED Agent: about one property's documents, or about the buildings of an inventory"""

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "server_enabled": "boolean",
                    "enabled": "boolean",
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
        organization's owner switched it off.
        """
        server_enabled = settings.SEED_AGENT_ENABLED
        if not self._available(request):
            message = "The SEED Agent is not set up on this server."
            if server_enabled:
                agent = OrganizationAgent.for_organization(self.get_organization(request, return_obj=True))
                message = "A SEED administrator switched the SEED Agent off." if agent.admin_disabled else "The SEED Agent is not enabled."
            return JsonResponse({"server_enabled": server_enabled, "enabled": False, "llm": None, "message": message})
        try:
            llm = AgentLLM()
        except AgentLLMError as exc:
            return JsonResponse({"server_enabled": server_enabled, "enabled": True, "llm": None, "message": str(exc)})
        info = llm.status()
        message = info.pop("error")
        info["location"] = "local" if llm.is_local else "remote"
        return JsonResponse({"server_enabled": server_enabled, "enabled": True, "llm": info, "message": message})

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
                        }
                    ]
                }
            )
        },
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(detail=False, methods=["GET"], url_path=r"property_views/(?P<property_view_id>\d+)/documents")
    def documents(self, request, property_view_id):
        """The documents uploaded for a property, and whether the agent has read them"""
        if not self._available(request):
            return _disabled()
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return _error("No such property.", status.HTTP_404_NOT_FOUND)
        documents = property_view.property.inventory_documents.annotate(chunk_count=Count("chunks")).order_by("-created", "-id")
        listed = []
        for document in documents:
            reading, error = document_state(document)
            listed.append(
                {
                    "id": document.id,
                    "filename": document.filename,
                    "file_type": document.get_file_type_display(),
                    "created": document.created,
                    "status": reading,
                    "chunk_count": document.chunk_count,
                    "indexed_at": document.indexed_at,
                    "error": error or None,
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
    def reindex(self, request, property_view_id):
        """Have the agent read a property's documents again (for example after the embedding model changed)"""
        if not self._available(request):
            return _disabled()
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return _error("No such property.", status.HTTP_404_NOT_FOUND)
        # Documents being read already are left to finish
        queued = queue_documents(documents_to_read(ALL, properties=[property_view.property]).values_list("pk", flat=True))
        return JsonResponse({"queued": queued}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        request=AutoSchemaHelper.json_body(
            {"question": "string", **HISTORY_FIELD},
            description="Properties:\n- question: What to ask about the property (up to 1000 characters)\n"
            "- history: Earlier messages of the conversation, as {role: user or assistant, content}",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(detail=False, methods=["POST"], url_path=r"property_views/(?P<property_view_id>\d+)/ask", throttle_classes=[AgentRateThrottle])
    def ask_property(self, request, property_view_id):
        """Ask a question about a property; answers come from its record and uploaded documents, with citations"""
        if not self._available(request):
            return _disabled()
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return _error("No such property.", status.HTTP_404_NOT_FOUND)
        question, history = _question_and_history(request)
        if question is None:
            return _error(f"Ask a question of up to {MAX_QUESTION_CHARS} characters.")
        logger.info("SEED Agent property question: user=%s property_view=%s", request.user.pk, property_view.pk)
        meter = self._meter(request, AgentUsage.PROPERTY_QUESTION)
        return self._stream(request, meter, PropertyAgent(meter=meter).ask(property_view, question, history))

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), PROPERTY_VIEW_ID],
        request=AutoSchemaHelper.json_body(
            {"detail": "boolean"},
            description="Properties:\n- detail: true for the technical version, which details everything the reference "
            "manuals give for each measure and ends with an action plan (default false)",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer"), has_hierarchy_access(property_view_id_kwarg="property_view_id")])
    @action(
        detail=False, methods=["POST"], url_path=r"property_views/(?P<property_view_id>\d+)/advise", throttle_classes=[AgentRateThrottle]
    )
    def advise_property(self, request, property_view_id):
        """Recommend energy efficiency measures for a property, from its systems, the ESTCP TKBL and the reference library"""
        if not self._available(request):
            return _disabled()
        property_view = self._property_view(request, property_view_id)
        if property_view is None:
            return _error("No such property.", status.HTTP_404_NOT_FOUND)
        detail = body_of(request).get("detail") is True
        logger.info("SEED Agent advisor: user=%s property_view=%s detail=%s", request.user.pk, property_view.pk, detail)
        meter = self._meter(request, AgentUsage.ADVICE)
        return self._stream(request, meter, Advisor(meter=meter).advise(property_view, detail=detail))

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"question": "string", "cycle_id": "integer", "inventory_type": "string", **HISTORY_FIELD},
            description="Properties:\n- question: What to ask about the buildings (up to 1000 characters)\n"
            "- cycle_id: The cycle whose buildings are searched\n- inventory_type: Only `properties` is supported\n"
            "- history: Earlier messages of the conversation, as {role: user or assistant, content}",
        ),
        responses={200: STREAM_RESPONSE},
    )
    @method_decorator([api_endpoint, has_perm("requires_viewer")])
    @action(detail=False, methods=["POST"], url_path=r"inventory/ask", throttle_classes=[AgentRateThrottle])
    def ask_inventory(self, request):
        """Ask which buildings match a description; the answer is a summary and a filter of the inventory grid"""
        if not self._available(request):
            return _disabled()
        body = body_of(request)
        if body.get("inventory_type", "properties") != "properties":
            return _error("Only properties can be asked about.")
        question, history = _question_and_history(request)
        if question is None:
            return _error(f"Ask a question of up to {MAX_QUESTION_CHARS} characters.")

        organization = self.get_organization(request, return_obj=True)
        try:
            cycle = Cycle.objects.get(pk=int(body.get("cycle_id") or 0), organization_id=organization.id)
        except (Cycle.DoesNotExist, TypeError, ValueError):
            return _error("No such cycle.", status.HTTP_404_NOT_FOUND)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id, organization_id=organization.id)
        logger.info("SEED Agent inventory question: user=%s organization=%s cycle=%s", request.user.pk, organization.pk, cycle.pk)
        meter = UsageMeter(organization.id, request.user.pk, AgentUsage.INVENTORY_QUESTION)
        return self._stream(request, meter, OrgAgent(meter=meter).ask(organization, access_level_instance, cycle, question, history))

    def _stream(self, request, meter: UsageMeter, events: Generator[dict]):
        """The events as a streamed response, holding one of the organization's stream slots until it closes"""
        organization_id = meter.organization_id
        if not acquire_stream(organization_id):
            events.close()
            return _error(
                "The SEED Agent is busy with other questions in this organization. Try again shortly.", status.HTTP_429_TOO_MANY_REQUESTS
            )
        return ndjson_response(request, metered(meter, events), on_close=lambda: release_stream(organization_id))

    def _meter(self, request, feature: str) -> UsageMeter:
        """What counts the tokens of a question the request's user asks in the request's organization"""
        return UsageMeter(self.get_organization(request, return_obj=True).id, request.user.pk, feature)

    def _available(self, request) -> bool:
        """Whether the agent is on for the request's organization: on for the server, and not switched off by its owner"""
        return OrganizationAgent.is_available(self.get_organization(request, return_obj=True))

    def _property_view(self, request, property_view_id) -> PropertyView | None:
        """The property view, if it belongs to the request's organization"""
        organization = self.get_organization(request, return_obj=True)
        return (
            PropertyView.objects.select_related("property__organization", "state", "cycle")
            .filter(pk=property_view_id, property__organization_id=organization.id)
            .first()
        )
