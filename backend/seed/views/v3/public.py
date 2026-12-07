"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.http import HttpResponse, JsonResponse
from django.utils.html import escape, format_html
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny

from seed.models import Cycle, Organization
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.public import (
    PUBLIC_HTML_CSP,
    PUBLIC_HTML_DISABLED,
    PUBLIC_HTML_HEADER,
    PUBLIC_HTML_STYLE,
    dict_to_table,
    get_request_cycles,
    page_navigation_link,
    public_feed,
    public_geojson,
)

# Query params read by `public_feed`
labels_param = AutoSchemaHelper.query_string_field(
    "labels",
    False,
    "Comma separated list of case sensitive label names. Results include inventory that has any of the listed labels "
    "(only if the organization enables public feed labels). Default is all inventory",
)
page_params = [
    AutoSchemaHelper.query_integer_field("page", False, "Page number. Default is 1"),
    AutoSchemaHelper.query_integer_field("per_page", False, "Results per page. Default is 100"),
]
feed_params = [
    labels_param,
    AutoSchemaHelper.query_string_field("cycles", False, "Comma separated list of cycle IDs. Default is all cycles"),
    AutoSchemaHelper.query_boolean_field("properties", False, "Whether to include properties. Default is true"),
    AutoSchemaHelper.query_boolean_field("taxlots", False, "Whether to include tax lots. Default is true"),
    *page_params,
]


@extend_schema(parameters=[AutoSchemaHelper.path_id_field("Organization ID")])
class PublicOrganizationViewSet(viewsets.ViewSet):
    """
    Public endpoints that do not require a login
    """

    permission_classes = [AllowAny]

    @extend_schema(
        parameters=feed_params,
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "pagination": {
                        "page": "integer",
                        "total_pages": "integer",
                        "per_page": "integer",
                        "property_count": "integer",
                        "taxlot_count": "integer",
                    },
                    "query_params": "object",
                    "organization": {"id": "integer", "name": "string"},
                    "data": {"properties": ["object"], "taxlots": ["object"]},
                },
                description="Each property/taxlot contains its view `id` and the organization's public columns. "
                "If the public feed is disabled, only a `detail` message is returned",
            )
        },
    )
    @action(detail=True, methods=["get"], url_path="feed.json")
    def feed_json(self, request, pk):
        """
        Returns all property and taxlot state data for a given organization as a json object. The results are ordered by "state.update".

        Optional and configurable url query_params:
        :query_param labels: comma separated list of case sensitive label names. Results will include inventory that has any of the listed labels. Default is all inventory
        :query_param cycles: comma separated list of cycle ids. Results include inventory from the listed cycles. Default is all cycles
        :query_param properties: boolean to return properties. Default is True
        :query_param taxlots: boolean to return taxlots. Default is True
        :query_param page: integer page number
        :query_param per_page: integer results per page

        Example requests:
        {seed_url}/api/v3/public/organizations/feed.json?{query_param1}={value1}&{query_param2}={value2}
        dev1.seed-platform.org/api/v3/public/organizations/1/feed.json
        dev1.seed-platform.org/api/v3/public/organizations/1/feed.json?page=2&labels=Compliant&cycles=1,2,3&taxlots=False
        """

        try:
            org = Organization.objects.get(pk=pk)
        except Organization.DoesNotExist:
            return JsonResponse({"error": "Organization does not exist"}, status=status.HTTP_404_NOT_FOUND)

        if not org.public_feed_enabled:
            return JsonResponse(
                {
                    "detail": f"Public feed is not enabled for organization '{org.name}'. Public endpoints can be enabled in organization settings"
                }
            )
        cycles = get_request_cycles(org, request)
        feed = public_feed(org, request, cycles)
        return JsonResponse(feed, json_dumps_params={"indent": 4}, status=status.HTTP_200_OK)

    @extend_schema(parameters=feed_params, responses={(200, "text/html"): OpenApiTypes.STR})
    @action(detail=True, methods=["get"], url_path="feed.html")
    def feed_html(self, request, pk):
        """
        Returns all property and taxlot state data for a given organization as an HTML string. The results are ordered by "state.update".

        Optional and configurable url query_params:
        :query_param labels: comma separated list of case sensitive label names. Results will include inventory that has any of the listed labels. Default is all inventory
        :query_param cycles: comma separated list of cycle ids. Results include inventory from the listed cycles. Default is all cycles
        :query_param properties: boolean to return properties. Default is True
        :query_param taxlots: boolean to return taxlots. Default is True
        :query_param page: integer page number
        :query_param per_page: integer results per page

        Example requests:
        {seed_url}/api/v3/public/organizations/feed.html?{query_param1}={value1}&{query_param2}={value2}
        dev1.seed-platform.org/api/v3/public/organizations/1/feed.html
        dev1.seed-platform.org/api/v3/public/organizations/1/feed.html?page=2&labels=Compliant&cycles=1,2,3&taxlots=False
        """

        try:
            org = Organization.objects.get(pk=pk)
        except Organization.DoesNotExist:
            return JsonResponse({"error": "Organization does not exist"}, status=status.HTTP_404_NOT_FOUND)

        if not org.public_feed_enabled:
            return HttpResponse(format_html(PUBLIC_HTML_DISABLED, org.name, org.id), headers={"Content-Security-Policy": PUBLIC_HTML_CSP})

        query_params = request.GET.copy()
        base_url = f"/api/v3/public/organizations/{pk}/feed.html"
        cycles = get_request_cycles(org, request)
        data = public_feed(org, request, cycles, "html")

        page_header = f"""
            <div class="page_title">
                <h1>Public Disclosure Data - {escape(org.name)}</h1>
            </div>
        """

        params = {**data.get("pagination"), **data.get("organization"), **data.get("query_params")}
        table_properties = ""
        if data["query_params"].get("properties"):
            table_properties = dict_to_table(data["data"].get("properties", []), "Properties", params)

        table_taxlots = ""
        if data["query_params"].get("taxlots"):
            table_taxlots = dict_to_table(data["data"].get("taxlots", []), "Tax Lots", params)

        page_controls = f"""
            <div class='table-controls'>
                <div class='page-num'>Page {data["pagination"]["page"]} of {data["pagination"]["total_pages"]}</div>
                <div class='nav-links'> {page_navigation_link(base_url, data["pagination"], query_params, False)}
                {page_navigation_link(base_url, data["pagination"], query_params, True)}</div>
            </div>
        """
        content = f"""
            <div class='content'>
                {page_header}
                {page_controls}
                {table_properties}
                {table_taxlots}
                {page_controls}
            </div>
        """
        html = f"""
            <html>
                <head>
                <style>
                    {PUBLIC_HTML_STYLE}
                </style>
                </head>
                <body>
                    {PUBLIC_HTML_HEADER}
                    {content}
                </body>
            </html>
        """

        return HttpResponse(html, headers={"Content-Security-Policy": PUBLIC_HTML_CSP})


class PublicCycleViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny]

    @extend_schema(
        parameters=[
            AutoSchemaHelper.path_id_field("Organization ID", name="organization_pk"),
            AutoSchemaHelper.path_id_field("Cycle ID"),
            AutoSchemaHelper.query_boolean_field("taxlots", False, "Whether to return tax lots instead of properties. Default is false"),
            labels_param,
            *page_params,
        ],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"type": "string", "name": "string", "features": ["object"]},
                description="A GeoJSON FeatureCollection. If the public GeoJSON is disabled, only a `detail` message is returned",
            )
        },
    )
    @action(detail=True, methods=["get"], url_path="geo.json")
    def geojson(self, request, organization_pk, pk):
        """
        Returns geojson data for selected inventory type within a specific cycle
        Optional and configurable query_params
        :query_param taxlots: boolean string to display taxlots or properties. Default is 'false', returning only properties.
        :query_param page: integer page number
        :query_param per_page: integer results per page
        Example Requests:
        {seed_url}/api/v3/public/organizations/{organization_id}/cycles/{cycle_id}/geo.json?{query_param1}={value1}
        dev1.seed-platform.org/api/v3/public/organizations/1/cycles/2/geo.json
        dev1.seed-platform.org/api/v3/public/organizations/1/cycles/2/geo.json?taxlots=true
        """
        try:
            org = Organization.objects.get(pk=organization_pk)
            cycle = Cycle.objects.get(organization_id=organization_pk, pk=pk)
        except Organization.DoesNotExist:
            return JsonResponse({"error": "Organization does not exist"}, status=status.HTTP_404_NOT_FOUND)
        except Cycle.DoesNotExist:
            return JsonResponse({"error": "Cycle does not exist"}, status=status.HTTP_404_NOT_FOUND)

        if not org.public_feed_enabled or not org.public_geojson_enabled:
            return JsonResponse(
                {
                    "detail": f"Public GeoJSON is not enabled for organization '{org.name}'. Public endpoints can be enabled in organization settings"
                }
            )

        geojson = public_geojson(org, cycle, request)

        return JsonResponse(geojson, json_dumps_params={"indent": 4}, status=status.HTTP_200_OK)
