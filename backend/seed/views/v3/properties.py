"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import contextlib
import io
import json
import logging
import os
import shutil
import tempfile
import time
from collections import defaultdict, namedtuple
from pathlib import Path

import pandas as pd
from buildingsync_asset_extractor.cts import building_sync_to_cts
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django_filters import CharFilter, DateFilter
from django_filters import rest_framework as filters
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from lxml import etree
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.renderers import JSONRenderer

from seed.building_sync.building_sync import BuildingSync, ParsingError
from seed.data_importer import tasks
from seed.data_importer.match import save_state_match
from seed.data_importer.meters_parser import MetersParser
from seed.data_importer.models import ImportFile, ImportRecord
from seed.data_importer.tasks import _save_pm_meter_usage_data_task
from seed.data_importer.utils import kbtu_thermal_conversion_factors, kgal_water_conversion_factors
from seed.decorators import ajax_request
from seed.hpxml.hpxml import HPXML, HPXMLError
from seed.lib.mcm.reader import SheetDoesNotExistError
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.decorators import has_hierarchy_access, has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import (
    AUDIT_USER_CREATE,
    AUDIT_USER_EDIT,
    DATA_STATE_MAPPING,
    DATA_STATE_MATCHING,
    MERGE_STATE_DELETE,
    MERGE_STATE_MERGED,
    MERGE_STATE_NEW,
    PORTFOLIO_RAW,
    SEED_DATA_SOURCES,
    Analysis,
    BuildingFile,
    Column,
    ColumnMappingProfile,
    Cycle,
    DerivedColumn,
    InventoryDocument,
    InventoryGroupMapping,
    Meter,
    Note,
    Organization,
    Property,
    PropertyAuditLog,
    PropertyMeasure,
    PropertyState,
    PropertyView,
    Simulation,
    TaxLotProperty,
    TaxLotView,
)
from seed.models import StatusLabel as Label
from seed.serializers.analyses import AnalysisSerializer
from seed.serializers.labels import LabelSerializer
from seed.serializers.pint import PintJSONEncoder
from seed.serializers.properties import (
    PropertySerializer,
    PropertyStatePromoteWritableSerializer,
    PropertyStateSerializer,
    PropertyViewAsStateSerializer,
    PropertyViewSerializer,
    UpdatePropertyPayloadSerializer,
)
from seed.serializers.taxlots import TaxLotViewSerializer
from seed.tasks import copy_properties_to_cycle, update_state_derived_data
from seed.utils.api import OrgMixin, ProfileIdMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.excel import write_template_dataframe
from seed.utils.inventory_filter import get_filtered_results
from seed.utils.labels import get_labels
from seed.utils.match import MergeLinkPairError, match_merge_link
from seed.utils.merge import merge_properties
from seed.utils.meters import PropertyMeterReadingsExporter
from seed.utils.properties import get_changed_fields, pair_unpair_property_taxlot, properties_across_cycles, update_result_with_master
from seed.utils.salesforce import update_salesforce_properties
from seed.utils.upload_checks import extension_of, upload_problem
from seed.views.v3.media import ModelForFileNotFoundError, check_file_permission

logger = logging.getLogger(__name__)

logging.basicConfig(format="%(asctime)s %(levelname)-8s %(message)s", level=logging.ERROR, datefmt="%Y-%m-%d %H:%M:%S")


def _xml_attachment(xml, filename):
    """
    Send exported XML as a download: it includes the elements of uploaded BuildingSync/HPXML files, so displaying it
    in the browser from SEED's origin could run scripts in it (e.g., an XHTML-namespaced script element)
    """
    response = HttpResponse(xml, content_type="application/xml")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# Global toggle that controls whether or not to display the raw extra
# data fields in the columns returned for the view.
DISPLAY_RAW_EXTRADATA = True
DISPLAY_RAW_EXTRADATA_TIME = True

ErrorState = namedtuple("ErrorState", ["status_code", "message"])

# Query parameters read by `seed.utils.inventory_filter.get_filtered_results`
FILTERED_RESULTS_PARAMETERS = [
    AutoSchemaHelper.query_org_id_field(),
    AutoSchemaHelper.query_integer_field(
        "cycle", required=False, description="The ID of the cycle to get properties from (defaults to the first cycle by name)"
    ),
    AutoSchemaHelper.query_integer_field("per_page", required=False, description="Number of properties per page (default is 1)"),
    AutoSchemaHelper.query_integer_field("page", required=False, description="Page to fetch"),
    AutoSchemaHelper.query_boolean_field(
        "include_related",
        required=False,
        description="If False, related data (i.e., Tax Lot data) is not added to the response (default is True)",
    ),
    AutoSchemaHelper.query_boolean_field(
        "ids_only",
        required=False,
        description="If True, only the IDs of the matching property views are returned (cannot be combined with page or per_page)",
    ),
    AutoSchemaHelper.query_integer_field(
        "profile_id", required=False, description="ID of the column list profile whose columns are returned"
    ),
    AutoSchemaHelper.query_string_field(
        "shown_column_ids", required=False, description="Comma-separated IDs of the columns to return (mutually exclusive with profile_id)"
    ),
    AutoSchemaHelper.query_array_field(
        "order_by", required=False, description="Column names to sort by; prefix a name with `-` for descending order", item_type="string"
    ),
]
FILTERED_RESULTS_RESPONSE = AutoSchemaHelper.schema_factory(
    {
        "pagination": {
            "page": "integer",
            "start": "integer",
            "end": "integer",
            "num_pages": "integer",
            "has_next": "boolean",
            "has_previous": "boolean",
            "total": "integer",
        },
        "cycle_id": "integer",
        "results": ["object"],
    },
    description="A page of property records (with their related tax lots, unless `include_related` is False). "
    "With `ids_only`, only `results` is returned, as a list of property view IDs.",
)
UPDATED_PROPERTY_VIEW_RESPONSE = AutoSchemaHelper.schema_factory(
    {"success": "boolean", "status": "string", "message": "string", "data": {"property_view": "object"}},
    description="`data.property_view` is the property view serialized with its state",
)
MATCH_MERGE_LINK_RESULT = {"match_merged_count": "integer", "match_link_count": "integer"}
STATUS_MESSAGE_RESPONSE = AutoSchemaHelper.schema_factory({"status": "string", "message": "string"})
UNITS_BY_METER_TYPE = {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}}
XLSX_RESPONSE = {(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): OpenApiTypes.BINARY}


class PropertyViewFilterBackend(filters.DjangoFilterBackend):
    """
    Used to add filters to the `search` view
    I was unable to find a better way to add the filterset_class to a single view

    TODO: Add this to seed/filtersets.py or seed/filters.py
    """

    def get_filterset_class(self, view, queryset=None):
        return PropertyViewFilterSet


class PropertyViewFilterSet(filters.FilterSet, OrgMixin):
    """
    Advanced filtering for PropertyView sets

    TODO: Add this to seed/filtersets.py
    """

    address_line_1 = CharFilter(field_name="state__address_line_1", lookup_expr="contains")
    identifier = CharFilter(method="identifier_filter")
    identifier_exact = CharFilter(method="identifier_exact_filter")
    cycle_start = DateFilter(field_name="cycle__start", lookup_expr="lte")
    cycle_end = DateFilter(field_name="cycle__end", lookup_expr="gte")

    class Meta:
        model = PropertyView
        fields = ["identifier", "address_line_1", "cycle", "property", "cycle_start", "cycle_end"]

    def identifier_filter(self, queryset, name, value):
        address_line_1 = Q(state__address_line_1__icontains=value)
        jurisdiction_property_id = Q(state__jurisdiction_property_id__icontains=value)
        custom_id_1 = Q(state__custom_id_1__icontains=value)
        pm_property_id = Q(state__pm_property_id__icontains=value)
        ubid = Q(state__ubid__icontains=value)

        query = address_line_1 | jurisdiction_property_id | custom_id_1 | pm_property_id | ubid
        return queryset.filter(query).order_by("-state__id")

    def identifier_exact_filter(self, queryset, name, value):
        address_line_1 = Q(state__address_line_1__iexact=value)
        jurisdiction_property_id = Q(state__jurisdiction_property_id__iexact=value)
        custom_id_1 = Q(state__custom_id_1__iexact=value)
        pm_property_id = Q(state__pm_property_id__iexact=value)
        ubid = Q(state__ubid__iexact=value)

        query = address_line_1 | jurisdiction_property_id | custom_id_1 | pm_property_id | ubid
        return queryset.filter(query).order_by("-state__id")


class PropertyViewSet(generics.GenericAPIView, viewsets.ViewSet, OrgMixin, ProfileIdMixin):
    renderer_classes = (JSONRenderer,)
    parser_classes = (JSONParser,)
    serializer_class = PropertySerializer
    # No action paginates through DRF (`list` and `filter` paginate their own results)
    pagination_class = None
    _organization = None

    # For the Swagger page, GenericAPIView asserts a value exists for `queryset`
    queryset = PropertyView.objects.none()

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(required=True),
            AutoSchemaHelper.query_integer_field(
                "profile_id", required=False, description="ID of the column list profile whose columns are returned (defaults to all)"
            ),
        ],
        filters=True,
        responses={
            200: AutoSchemaHelper.schema_factory(
                [
                    {
                        "id": "integer",
                        "property": "integer",
                        "created": "datetime",
                        "updated": "datetime",
                        "state": "object",
                        "cycle": {"id": "integer", "name": "string", "start": "datetime", "end": "datetime", "created": "datetime"},
                        "certifications": ["object"],
                    }
                ],
                description="The matching property views, most recently created state first",
            )
        },
    )
    @method_decorator([has_perm("requires_viewer")])
    @action(detail=False, filter_backends=[PropertyViewFilterBackend])
    def search(self, request):
        """
        Filters the property views accessible to the user.
        This is different from the properties/filter API because of the available
        filtering parameters and because this view does not use list views for rendering
        """
        # here be dragons
        org_id = self.get_organization(self.request)
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        qs = PropertyView.objects.filter(
            property__organization_id=org_id,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
        ).order_by("-state__id")

        # this is the entrypoint to the filtering backend
        # https://www.django-rest-framework.org/api-guide/filtering/#custom-generic-filtering
        qs = self.filter_queryset(qs)

        # converting QuerySet to list b/c serializer will only use column list profile this way
        return JsonResponse(
            PropertyViewAsStateSerializer(list(qs), context={"request": request}, many=True).data,
            safe=False,
        )

    def _move_relationships(self, old_state, new_state):
        """
        In general, we move the old relationships to the new state since the old state should not be
        accessible anymore. If we ever unmerge, then we need to decide who gets the data.. both?

        :param old_state: PropertyState
        :param new_state: PropertyState
        :return: PropertyState, updated new_state
        """
        for s in old_state.scenarios.all():
            s.property_state = new_state
            s.save()

        # Move the measures to the new state
        for m in PropertyMeasure.objects.filter(property_state=old_state):
            m.property_state = new_state
            m.save()

        # Move the old building file to the new state to preserve the history
        for b in old_state.building_files.all():
            b.property_state = new_state
            b.save()

        for s in Simulation.objects.filter(property_state=old_state):
            s.property_state = new_state
            s.save()

        return new_state

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(required=True),
            AutoSchemaHelper.query_integer_field(
                name="cycle_id",
                required=False,
                description="Optional cycle id to restrict is_applied ids to only those in the specified cycle",
            ),
            AutoSchemaHelper.query_string_field(
                "q", required=False, description="Text search restricting the property views considered for is_applied"
            ),
            AutoSchemaHelper.query_string_field(
                "filter_params", required=False, description="JSON object of filters restricting the property views considered"
            ),
        ],
        request=AutoSchemaHelper.json_body(
            {
                "selected": ["integer"],
                "label_names": ["string"],
            },
            description="- selected: Property View IDs to be checked for which labels are applied\n"
            "- label_names: list of label names to query",
        ),
        responses={200: LabelSerializer(many=True)},
    )
    @method_decorator([has_perm("requires_viewer")])
    @action(detail=False, methods=["POST"])
    def labels(self, request):
        """
        Returns a list of all labels where the is_applied field
        in the response pertains to the labels applied to property_view
        """
        # labels are attached to the organization, but newly created ones in a suborg are
        # part of the suborg.  A parent org's label should not be a factor of the current orgs labels,
        # but that isn't the current state of the system. This needs to be reworked when
        # we deal with accountability hierarchies.
        # organization = self.get_organization(request)
        super_organization = self.get_parent_org(request)

        labels_qs = Label.objects.filter(super_organization=super_organization).order_by("name").distinct()

        # if label_names is present, then get only those labels
        if request.data.get("label_names", None):
            labels_qs = labels_qs.filter(name__in=request.data.get("label_names"))

        # TODO: refactor to avoid passing request here
        return get_labels(request, labels_qs, super_organization, "property_view")

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(required=True)],
        request=AutoSchemaHelper.json_body(
            {
                "interval": (("Exact", "Exact"), ("Month", "Month"), ("Year", "Year")),
                "excluded_meter_ids": ["integer"],
            },
            required=["interval", "excluded_meter_ids"],
            description="Properties:\n- interval: aggregation interval of the readings\n- excluded_meter_ids: array of meter IDs to exclude",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"readings": ["object"], "column_defs": ["object"]},
                description="Readings keyed by the time columns and one column per meter, and the definitions of those columns",
            )
        },
    )
    @method_decorator(
        [
            ajax_request,
            has_perm("requires_viewer"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["POST"])
    def meter_usage(self, request, pk):
        """
        Retrieves meter usage information for the meters not in the excluded_meter_ids list
        """
        body = dict(request.data)
        interval = body["interval"]
        excluded_meter_ids = body["excluded_meter_ids"]
        org_id = self.get_organization(request)

        property_view = PropertyView.objects.get(pk=pk, cycle__organization_id=org_id)
        property_id = property_view.property.id
        scenario_ids = [s.id for s in property_view.state.scenarios.all()]

        meters = Meter.objects.filter(Q(property_id=property_id) | Q(scenario_id__in=scenario_ids)).exclude(pk__in=excluded_meter_ids)
        exporter = PropertyMeterReadingsExporter(meters, org_id)

        return exporter.readings_and_column_defs(interval)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.path_id_field(description="ID of the property (not the property view)"),
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=False, description="Only return analyses of this cycle"),
        ],
        request=None,
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "analyses": ["object"]},
                description="Each analysis also includes the property view info and highlights of the property",
            )
        },
    )
    @method_decorator(
        [
            ajax_request,
            has_perm("requires_viewer"),
            has_hierarchy_access(property_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def analyses(self, request, pk):
        organization_id = self.get_organization(request)
        cycle_id = request.query_params.get("cycle_id")
        if cycle_id is not None:
            try:
                cycle_id = int(cycle_id)
            except ValueError:
                return JsonResponse({"status": "error", "message": "cycle_id must be an integer"}, status=status.HTTP_400_BAD_REQUEST)

        # As for the analyses endpoints, only analyses within the user's access level instance are listed, e.g., not an
        # ancestor's portfolio analysis that includes this property (whose results cover the rest of its portfolio)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        analyses_queryset = Analysis.objects.filter(
            organization=organization_id,
            analysispropertyview__property=pk,
            access_level_instance__lft__gte=access_level_instance.lft,
            access_level_instance__rgt__lte=access_level_instance.rgt,
        )
        if cycle_id is not None:
            analyses_queryset = analyses_queryset.filter(analysispropertyview__cycle_id=cycle_id)

        analyses = []
        for analysis in analyses_queryset.distinct().order_by("-id"):
            serialized_analysis = AnalysisSerializer(analysis).data
            serialized_analysis.update(analysis.get_property_view_info(pk))
            serialized_analysis.update({"highlights": analysis.get_highlights(pk, cycle_id)})
            analyses.append(serialized_analysis)

        return {"status": "success", "analyses": analyses}

    @extend_schema(parameters=FILTERED_RESULTS_PARAMETERS, responses={200: FILTERED_RESULTS_RESPONSE})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_viewer"),
        ]
    )
    def list(self, request):
        """
        List all the properties	with all columns

        Other query parameters named `<column_name>` or `<column_name>__<lookup>` filter the properties by column value.
        """
        return get_filtered_results(request, "property", profile_id=-1)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(required=False, description="Organization ID (required here or in the body)"),
        ],
        request=AutoSchemaHelper.json_body(
            {
                "organization_id": "integer",
                "profile_id": "integer",
                "cycle_ids": ["integer"],
            },
            description="Properties:\n"
            "- organization_id: ID of organization (required here or as a query parameter)\n"
            "- profile_id: Either an id of a list settings profile, or undefined (-1, the default, returns all columns)\n"
            "- cycle_ids: The IDs of the cycle to get properties",
        ),
        responses={
            200: {
                "type": "object",
                "additionalProperties": {"type": "array", "items": {"type": "object"}},
                "description": "Property records keyed by cycle ID",
            }
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_viewer"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def filter_by_cycle(self, request):
        """
        List all the properties	with all columns
        """
        # NOTE: we are using a POST http method b/c swagger and django handle
        # arrays differently in query parameters. ie this is just simpler
        org_id = self.get_organization(request)
        profile_id = request.data.get("profile_id", -1)
        cycle_ids = request.data.get("cycle_ids", [])

        if not org_id:
            return JsonResponse(
                {"status": "error", "message": "Need to pass organization_id as query parameter"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            if profile_id is not None:
                profile_id = int(profile_id)
            if not isinstance(cycle_ids, list):
                raise TypeError
            cycle_ids = [int(cycle_id) for cycle_id in cycle_ids]
        except (TypeError, ValueError, OverflowError):
            return JsonResponse(
                {"status": "error", "message": "profile_id must be an integer and cycle_ids must be a list of integers"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        response = properties_across_cycles(org_id, ali, profile_id, cycle_ids)

        return JsonResponse(response)

    @extend_schema(
        parameters=FILTERED_RESULTS_PARAMETERS,
        request=AutoSchemaHelper.json_body(
            {
                "profile_id": "integer",
                "access_level_instance_id": "integer",
                "include_view_ids": ["integer"],
                "exclude_view_ids": ["integer"],
                "include_property_ids": ["integer"],
            },
            description="Properties:\n"
            "- profile_id: Either an id of a list settings profile, or undefined (the `profile_id` query parameter takes precedence)\n"
            "- access_level_instance_id: Only return properties within this access level instance (defaults to the user's)\n"
            "- include_view_ids: Only return these property views\n"
            "- exclude_view_ids: Do not return these property views\n"
            "- include_property_ids: Only return the views of these properties",
        ),
        responses={200: FILTERED_RESULTS_RESPONSE},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_viewer"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def filter(self, request):
        """
        List all the properties

        Other query parameters named `<column_name>` or `<column_name>__<lookup>` filter the properties by column value.
        """
        if "profile_id" not in request.data or request.data["profile_id"] == "None":
            profile_id = None
        else:
            profile_id = request.data["profile_id"]

            # ensure that profile_id is an int
            with contextlib.suppress(TypeError):
                profile_id = int(profile_id)

        return get_filtered_results(request, "property", profile_id=profile_id)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(required=True)],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"]},
            required=["property_view_ids"],
            description="Properties:\n- property_view_ids: array containing Property view IDs.",
        ),
        responses={200: AutoSchemaHelper.schema_factory("boolean", description="Whether any of the properties have meters")},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_viewer"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def meters_exist(self, request):
        """
        Check to see if the given Properties (given by ID) have Meters.
        """
        org_id = self.get_organization(request)
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        property_view_ids = request.data.get("property_view_ids", [])
        property_views = PropertyView.objects.filter(
            id__in=property_view_ids,
            cycle__organization_id=org_id,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
        )

        # Check that property_view_ids given are all contained within given org.
        if (property_views.count() != len(property_view_ids)) or len(property_view_ids) == 0:
            return {"status": "error", "message": "Cannot check meters for given records."}

        return Meter.objects.filter(property_id__in=Subquery(property_views.values("property_id"))).exists()

    @extend_schema(
        responses={
            200: {
                "type": "object",
                "properties": {"energy": UNITS_BY_METER_TYPE, "water": UNITS_BY_METER_TYPE},
                "description": "Valid units keyed by meter type, for energy and water meters",
            }
        }
    )
    @method_decorator(
        [
            ajax_request,
        ]
    )
    @action(detail=False, methods=["GET"])
    def valid_meter_types_and_units(self, request):
        """
        Returns the valid type for units.

        The valid type and unit combinations are built from US Thermal Conversion
        values. As of this writing, the valid combinations are the same as for
        Canadian conversions, even though the actual factors may differ between
        the two.
        (https://portfoliomanager.energystar.gov/pdf/reference/Thermal%20Conversions.pdf)
        """
        types_and_units = {
            "energy": {type: list(units.keys()) for type, units in kbtu_thermal_conversion_factors("US").items()},
            "water": {type: list(units.keys()) for type, units in kgal_water_conversion_factors("US").items()},
        }
        return types_and_units

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"]}, required=["property_view_ids"], description="Array containing property view ids to merge"
        ),
        responses={200: AutoSchemaHelper.schema_factory({"status": "string", **MATCH_MERGE_LINK_RESULT})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def merge(self, request):
        """
        Merge multiple property records into a single new record, and run this
        new record through a match and merge round within its current Cycle.
        """
        body = request.data
        organization_id = int(self.get_organization(request))
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)

        property_view_ids = body.get("property_view_ids", [])
        property_states = PropertyView.objects.filter(
            id__in=property_view_ids,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
            cycle__organization_id=organization_id,
        ).values("id", "state_id")
        # get the state ids in order according to the given view ids
        property_states_dict = {p["id"]: p["state_id"] for p in property_states}
        property_state_ids = [property_states_dict[view_id] for view_id in property_view_ids if view_id in property_states_dict]

        if len(property_state_ids) != len(property_view_ids):
            return {"status": "error", "message": "All records not found."}

        # Check the number of state_ids to merge
        if len(property_state_ids) < 2:
            return JsonResponse(
                {"status": "error", "message": "At least two ids are necessary to merge"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            with transaction.atomic():
                merged_state = merge_properties(property_state_ids, organization_id, "Manual Match")
                view = merged_state.propertyview_set.first()
                merge_count, link_count, _view = match_merge_link(merged_state, view.property.access_level_instance, view.cycle)

        except MergeLinkPairError:
            return JsonResponse(
                {"status": "error", "message": "These two properties have different alis."}, status=status.HTTP_400_BAD_REQUEST
            )

        update_derived_data([_view.state.id], organization_id)

        return {
            "status": "success",
            "match_merged_count": merge_count,
            "match_link_count": link_count,
        }

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=None,
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "view_id": "integer"}, description="`view_id` is one of the two resulting property views"
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=True, methods=["PUT"])
    def unmerge(self, request, pk=None):
        """
        Unmerge a property view into two property views
        """
        try:
            ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
            old_view = PropertyView.objects.select_related("property", "cycle", "state").get(
                id=pk,
                property__organization_id=self.get_organization(request),
                property__access_level_instance__lft__gte=ali.lft,
                property__access_level_instance__rgt__lte=ali.rgt,
            )
        except PropertyView.DoesNotExist:
            return {"status": "error", "message": f"property view with id {pk} does not exist"}

        # Duplicate pairing
        paired_view_ids = list(
            TaxLotProperty.objects.filter(property_view_id=old_view.id).order_by("taxlot_view_id").values_list("taxlot_view_id", flat=True)
        )

        # Capture previous associated labels
        label_ids = list(old_view.labels.all().values_list("id", flat=True))

        groupings = set(old_view.property.group_mappings.all().values_list("group_id", flat=True))

        notes = old_view.notes.all()
        for note in notes:
            note.property_view = None

        merged_state = old_view.state
        if merged_state.data_state != DATA_STATE_MATCHING or merged_state.merge_state != MERGE_STATE_MERGED:
            return {"status": "error", "message": f"property view with id {pk} is not a merged property view"}

        log = PropertyAuditLog.objects.select_related("parent_state1", "parent_state2").filter(state=merged_state).order_by("-id").first()

        if log.parent_state1 is None or log.parent_state2 is None:
            return {"status": "error", "message": f"property view with id {pk} must have two parent states"}

        state1 = log.parent_state1
        state2 = log.parent_state2
        cycle_id = old_view.cycle_id

        # Clone the property record twice, then copy over meters
        old_property = old_view.property

        new_property_2 = Property.objects.get(pk=old_property.id)
        new_property_2.id = None
        new_property_2.save()

        Property.objects.get(pk=new_property_2.id).copy_meters(old_view.property_id)

        # Create the views
        new_view1 = PropertyView(cycle_id=cycle_id, property_id=old_property.id, state=state1)
        new_view2 = PropertyView(cycle_id=cycle_id, property_id=new_property_2.id, state=state2)

        # Mark the merged state as deleted
        merged_state.merge_state = MERGE_STATE_DELETE
        merged_state.save()

        # Change the merge_state of the individual states
        if log.parent1.name in {"Import Creation", "Manual Edit"} and log.parent1.import_filename is not None:
            # State belongs to a new record
            state1.merge_state = MERGE_STATE_NEW
        else:
            state1.merge_state = MERGE_STATE_MERGED
        if log.parent2.name in {"Import Creation", "Manual Edit"} and log.parent2.import_filename is not None:
            # State belongs to a new record
            state2.merge_state = MERGE_STATE_NEW
        else:
            state2.merge_state = MERGE_STATE_MERGED
        # In most cases data_state will already be 3 (DATA_STATE_MATCHING), but if one of the parents was a
        # de-duplicated record then data_state will be 0. This step ensures that the new states will be 3.
        state1.data_state = DATA_STATE_MATCHING
        state2.data_state = DATA_STATE_MATCHING
        state1.save()
        state2.save()

        # Delete the audit log entry for the merge
        log.delete()

        old_view.delete()
        new_view1.save()
        new_view2.save()

        # Associate labels
        label_objs = Label.objects.filter(pk__in=label_ids)
        new_view1.labels.set(label_objs)
        new_view2.labels.set(label_objs)

        # Duplicate notes to the new views
        for note in notes:
            created = note.created
            updated = note.updated
            note.id = None
            note.property_view = new_view1
            note.save()
            ids = [note.id]
            note.id = None
            note.property_view = new_view2
            note.save()
            ids.append(note.id)
            # Correct the created and updated times to match the original note
            Note.objects.filter(id__in=ids).update(created=created, updated=updated)

        for group in list(groupings):
            InventoryGroupMapping(property=new_view1.property, group_id=group).save()
            InventoryGroupMapping(property=new_view2.property, group_id=group).save()

        Note.objects.create(
            organization=old_property.organization,
            note_type=Note.LOG,
            name="Unmerged Property",
            text=f"This PropertyView was unmerged from PropertyView id {new_view1.id}",
            user=request.user,
            property_view=new_view2,
        )

        for paired_view_id in paired_view_ids:
            TaxLotProperty(primary=True, cycle_id=cycle_id, property_view_id=new_view1.id, taxlot_view_id=paired_view_id).save()
            TaxLotProperty(primary=True, cycle_id=cycle_id, property_view_id=new_view2.id, taxlot_view_id=paired_view_id).save()

        return {"status": "success", "view_id": new_view1.id}

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"data": ["object"]},
                description="The state of each view of the property, latest cycle first, with its `cycle_id` and `view_id`",
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_viewer"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def links(self, request, pk=None):
        """
        Get property details for each linked property across org cycles
        """
        organization_id = self.get_organization(request)
        base_view = PropertyView.objects.select_related("cycle").filter(pk=pk, cycle__organization_id=organization_id)

        if base_view.exists():
            result = {"data": []}

            # Grab extra_data columns to be shown in the results
            all_extra_data_columns = Column.objects.filter(
                organization_id=organization_id, is_extra_data=True, table_name="PropertyState"
            ).values_list("column_name", flat=True)

            linked_views = (
                PropertyView.objects.select_related("cycle")
                .filter(property_id=base_view.get().property_id, cycle__organization_id=organization_id)
                .order_by("-cycle__start")
            )
            for linked_view in linked_views:
                state_data = PropertyStateSerializer(linked_view.state, all_extra_data_columns=all_extra_data_columns).data

                state_data["cycle_id"] = linked_view.cycle.id
                state_data["view_id"] = linked_view.id
                result["data"].append(state_data)

            return JsonResponse(result, encoder=PintJSONEncoder, status=status.HTTP_200_OK)
        else:
            result = {"status": "error", "message": f"property view with id {pk} does not exist in given organization"}
            return JsonResponse(result)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=None,
        responses={200: AutoSchemaHelper.schema_factory({"view_id": "integer", **MATCH_MERGE_LINK_RESULT})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["POST"])
    def match_merge_link(self, request, pk=None):
        """
        Runs match merge link for an individual property.

        The returned view_id is the resulting property view, which is the given
        view if it was not involved in a merge.
        """
        org_id = self.get_organization(request)

        property_view = PropertyView.objects.get(pk=pk, cycle__organization_id=org_id)
        try:
            with transaction.atomic():
                merge_count, link_count, view = match_merge_link(
                    property_view.state, property_view.property.access_level_instance, property_view.cycle
                )

        except MergeLinkPairError:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "This property shares matching criteria with at least one property in a different ali. This should not happen. Please contact your system administrator.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = {
            "view_id": view.id,
            "match_merged_count": merge_count,
            "match_link_count": link_count,
        }

        if merge_count > 0:
            update_derived_data([view.state.id], org_id)

        return JsonResponse(result)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field(
                "taxlot_id",
                required=True,
                description="The ID of the tax lot view to pair up with this property view",
            ),
        ],
        request=None,
        responses={200: STATUS_MESSAGE_RESPONSE},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["PUT"])
    def pair(self, request, pk=None):
        """
        Pair a taxlot to this property
        """
        return self._pair_unpair(request, pk, True)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field(
                "taxlot_id",
                required=True,
                description="The ID of the tax lot view to unpair from this property view",
            ),
        ],
        request=None,
        responses={200: STATUS_MESSAGE_RESPONSE},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["PUT"])
    def unpair(self, request, pk=None):
        """
        Unpair a taxlot from this property
        """
        return self._pair_unpair(request, pk, False)

    def _pair_unpair(self, request, pk, pair):
        try:
            taxlot_id = int(request.query_params["taxlot_id"])
        except (KeyError, ValueError):
            return JsonResponse(
                {"status": "error", "message": "Query param `taxlot_id` is either missing or invalid"}, status=status.HTTP_400_BAD_REQUEST
            )
        organization_id = int(self.get_organization(request))
        return pair_unpair_property_taxlot(int(pk), taxlot_id, organization_id, pair, request.access_level_instance_id)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"]}, required=["property_view_ids"], description="A list of property view ids to delete"
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "properties": "integer", "message": "string"},
                description='`properties` is the number of deleted property states; `status` is "warning" if none were deleted',
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["DELETE"])
    def batch_delete(self, request):
        """
        Batch delete several properties
        """
        org_id = self.get_organization(request)
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)

        property_view_ids = request.data.get("property_view_ids", [])
        group_mapping_ids = list(InventoryGroupMapping.objects.filter(property__views__in=property_view_ids).values_list("id", flat=True))
        property_state_ids = PropertyView.objects.filter(
            id__in=property_view_ids,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
            cycle__organization_id=org_id,
        ).values_list("state_id", flat=True)
        resp = PropertyState.objects.filter(pk__in=Subquery(property_state_ids)).delete()

        if resp[0] == 0:
            return JsonResponse({"status": "warning", "message": "No action was taken"})

        # Delete orphaned mappings
        InventoryGroupMapping.objects.filter(id__in=group_mapping_ids, property__views__isnull=True).delete()

        return JsonResponse({"status": "success", "properties": resp[1]["seed.PropertyState"]})

    def _get_property_view(self, pk):
        """
        Return the property view

        :param pk: id, The property view ID
        :param cycle_pk: cycle
        :return:
        """
        try:
            property_view = PropertyView.objects.select_related("property", "cycle", "state").get(
                id=pk, property__organization_id=self.get_organization(self.request)
            )
            result = {"status": "success", "property_view": property_view}
        except PropertyView.DoesNotExist:
            result = {"status": "error", "message": f"property view with id {pk} does not exist"}
        return result

    def _get_taxlots(self, pk):
        lot_view_pks = TaxLotProperty.objects.filter(property_view_id=pk).values_list("taxlot_view_id", flat=True)
        lot_views = TaxLotView.objects.filter(pk__in=lot_view_pks).select_related("cycle", "state").prefetch_related("labels")
        lots = []
        for lot in lot_views:
            lots.append(TaxLotViewSerializer(lot).data)
        return lots

    def get_history(self, property_view, user):
        """Return history in reverse order"""

        # access the history from the property state
        history, master = property_view.state.history()

        # convert the history and master states to StateSerializers
        master["state"] = PropertyStateSerializer(master["state_data"]).data
        del master["state_data"]
        del master["state_id"]

        for h in history:
            h["state"] = PropertyStateSerializer(h["state_data"]).data
            del h["state_data"]
            del h["state_id"]
            # e.g., the file of an import by a user of an ancestor access level instance holds other access level
            # instances' records, so the user cannot download it (see `check_file_permission`)
            if h["file"] and not self._can_download_media_file(user, h["file"]):
                h["file"] = None

        return history, master

    @staticmethod
    def _can_download_media_file(user, media_url):
        """Whether the user can download a media file by its URL (see `MediaViewSet`)"""
        if not media_url.startswith(settings.MEDIA_URL):
            return False
        try:
            return check_file_permission(user, media_url.removeprefix(settings.MEDIA_URL))
        except ModelForFileNotFoundError:
            return False

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "status": "string",
                    "cycle": "object",
                    "property": "object",
                    "labels": ["integer"],
                    "state": "object",
                    "taxlots": ["object"],
                    "history": ["object"],
                    "changed_fields": "object",
                    "date_edited": "integer",
                    "source": "string",
                    "filename": "string",
                }
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_view_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    def retrieve(self, request, pk=None):
        """
        Get property details
        """
        result = self._get_property_view(pk)
        if result.get("status", None) != "error":
            property_view = result.pop("property_view")
            result = {"status": "success"}
            result.update(PropertyViewSerializer(property_view).data)
            # remove PropertyView id from result
            result.pop("id")

            # Grab extra_data columns to be shown in the result
            organization_id = self.get_organization(request)
            all_extra_data_columns = Column.objects.filter(
                organization_id=organization_id, is_extra_data=True, table_name="PropertyState"
            ).values_list("column_name", flat=True)

            result["state"] = PropertyStateSerializer(property_view.state, all_extra_data_columns=all_extra_data_columns).data
            result["taxlots"] = self._get_taxlots(property_view.pk)
            result["history"], master = self.get_history(property_view, request.user)
            result = update_result_with_master(result, master)
            return JsonResponse(result, encoder=PintJSONEncoder, status=status.HTTP_200_OK)
        else:
            return JsonResponse(result, status=status.HTTP_404_NOT_FOUND)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
        ],
        request=AutoSchemaHelper.json_body(
            {
                "cycle_id": "integer",
                "view_ids": ["integer"],
                "column_ids": ["integer"],
            },
            required=["cycle_id", "view_ids"],
            description="Properties:\n"
            "- cycle_id: ID of the cycle to copy the properties into\n"
            "- view_ids: IDs of the property views to copy\n"
            "- column_ids: IDs of the columns to copy (matching criteria columns are always copied; defaults to all columns)",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "progress": "number", "progress_key": "string", "unique_id": "string", "func_name": "string"},
                description="Progress data of the background copy. Poll `/api/v3/progress/{progress_key}/` for its result.",
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def copy_to_cycle(self, request):
        """
        Copy property views into another cycle, in the background
        """
        org_id = self.get_organization(self.request)
        data = request.data
        cycle_pk = data.get("cycle_id", None)
        view_ids = data.get("view_ids", None)
        column_ids = data.get("column_ids", None)

        #  get cycle
        try:
            Cycle.objects.get(pk=cycle_pk, organization_id=org_id)
        except Cycle.DoesNotExist:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Invalid cycle_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # only copy the organization's views within the user's access level instance
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        view_ids = list(
            PropertyView.objects.filter(
                id__in=view_ids,
                property__organization_id=org_id,
                property__access_level_instance__lft__gte=ali.lft,
                property__access_level_instance__rgt__lte=ali.rgt,
            ).values_list("id", flat=True)
        )

        result = copy_properties_to_cycle(view_ids, cycle_pk, column_ids, org_id, access_level_instance_id=ali.id)
        return JsonResponse(result)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
        ],
        request=AutoSchemaHelper.json_body(
            {
                "cycle_id": "integer",
                "access_level_instance_id": "integer",
                "state": "object",
            },
            required=["cycle_id", "state"],
            description="Properties:\n"
            "- cycle_id: ID of the cycle to create the property in\n"
            "- access_level_instance_id: Access level instance of the new property (defaults to the user's)\n"
            "- state: PropertyState fields of the new property (extra_data keys must match existing columns)",
        ),
        responses={
            201: AutoSchemaHelper.schema_factory(
                {
                    "status": "string",
                    "property_view_id": "integer",
                    "property_state_id": "integer",
                    "property_id": "integer",
                    "view": "object",
                }
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    def create(self, request):
        """
        Create a propertyState and propertyView via promote for given cycle
        """
        org_id = self.get_organization(self.request)
        data = request.data if isinstance(request.data, dict) else {}

        # get state data
        property_state_data = data.get("state", None)
        cycle_pk = data.get("cycle_id", None)
        access_level_instance_id = data.get("access_level_instance_id", None)

        if cycle_pk is None:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Missing required parameter cycle_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if property_state_data is None:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Missing required parameter state",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(property_state_data, dict) or not isinstance(property_state_data.get("extra_data") or {}, dict):
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Invalid state",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # set raw ali
        user_ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        if access_level_instance_id is None:
            state_ali = user_ali
        else:
            try:
                state_ali = AccessLevelInstance.objects.filter(pk=access_level_instance_id).first()
            except (TypeError, ValueError):
                return JsonResponse({"status": "error", "message": "Invalid access_level_instance_id"}, status=status.HTTP_400_BAD_REQUEST)

            if state_ali is None or not (user_ali == state_ali or state_ali.is_descendant_of(user_ali)):
                return JsonResponse({"status": "error", "message": "No such resource."}, status=status.HTTP_404_NOT_FOUND)

        property_state_data["raw_access_level_instance_id"] = state_ali.id

        # ensure that state organization_id is set to org in the request
        state_org_id = property_state_data.get("organization_id", org_id)
        if state_org_id != org_id:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "State organization_id does not match request organization_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        property_state_data["organization_id"] = state_org_id

        # get cycle
        try:
            cycle = Cycle.objects.get(pk=cycle_pk, organization_id=org_id)
        except (Cycle.DoesNotExist, TypeError, ValueError):
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Invalid cycle_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # set empty strings to None
        for key, val in property_state_data.items():
            if val == "":
                property_state_data[key] = None

        # extra data fields that do not match existing columns will not be imported
        extra_data_columns = list(
            Column.objects.filter(
                organization_id=org_id, table_name="PropertyState", is_extra_data=True, derived_column_id=None
            ).values_list("column_name", flat=True)
        )

        extra_data = property_state_data.get("extra_data") or {}
        new_data = {}

        for k, v in extra_data.items():
            # keep only those that match a column
            if k in extra_data_columns:
                new_data[k] = v

        property_state_data["extra_data"] = new_data

        # this serializer is meant to be used by a `create` action
        property_state_serializer = PropertyStatePromoteWritableSerializer(data=property_state_data)

        try:
            valid = property_state_serializer.is_valid()
        except ValueError as e:
            return JsonResponse({"status": "error", "message": f"Invalid state: {e!s}"}, status=status.HTTP_400_BAD_REQUEST)

        if valid:
            # create the new property state, and perform an initial save
            new_state = property_state_serializer.save()
            # set `merge_state` to new, rather than unknown
            new_state.merge_state = MERGE_STATE_NEW

            # Log this appropriately - "Import Creation" ?
            PropertyAuditLog.objects.create(
                organization_id=org_id,
                parent1=None,
                parent2=None,
                parent_state1=None,
                parent_state2=None,
                state=new_state,
                name="Import Creation",
                description="Creation from API",
                import_filename=None,
                record_type=AUDIT_USER_CREATE,
            )

            # promote to view
            view = new_state.promote(cycle)

            return JsonResponse(
                {
                    "status": "success",
                    "property_view_id": view.id,
                    "property_state_id": new_state.id,
                    "property_id": view.property.id,
                    "view": PropertyViewSerializer(view).data,
                },
                encoder=PintJSONEncoder,
                status=status.HTTP_201_CREATED,
            )

        else:
            # invalid request
            return JsonResponse(
                {"status": "error", "message": f"Invalid state: {property_state_serializer.errors}"}, status=status.HTTP_400_BAD_REQUEST
            )

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body({"view_ids": ["integer"]}, description="List of property view ids"),
        responses={200: AutoSchemaHelper.schema_factory({"status": "string", "properties": ["integer"]})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_view_data"),
        ]
    )
    @action(detail=False, methods=["post"])
    def get_canonical_properties(self, request):
        """
        List all the canonical properties associated with provided view ids
        """
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        view_ids = request.data.get("view_ids", [])
        property_queryset = PropertyView.objects.filter(
            id__in=view_ids,
            property__organization_id=ali.organization_id,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
        ).distinct()
        property_ids = list(property_queryset.values_list("property_id", flat=True))
        return JsonResponse({"status": "success", "properties": property_ids})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=UpdatePropertyPayloadSerializer,
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "state": "object", "view_id": "integer", **MATCH_MERGE_LINK_RESULT},
                description="`state` is the updated state, and `view_id` the property view after matching and merging",
            ),
            204: OpenApiResponse(description="The state is unchanged (the records are identical)"),
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    def update(self, request, pk=None):
        """
        Update a property and run the updated record through a match and merge
        round within its current Cycle.
        """
        data = request.data

        result = self._get_property_view(pk)
        if result.get("status", None) != "error":
            property_view = result.pop("property_view")
            property_state_data = PropertyStateSerializer(property_view.state).data

            # get the property state information from the request
            new_property_state_data = data["state"]

            # set empty strings to None
            for key, val in new_property_state_data.items():
                if val == "":
                    new_property_state_data[key] = None

            changed_fields, previous_data = get_changed_fields(property_state_data, new_property_state_data)
            if not changed_fields:
                result.update({"status": "success", "message": "Records are identical"})
                return JsonResponse(result, status=status.HTTP_204_NO_CONTENT)
            else:
                # Not sure why we are going through the pain of logging this all right now... need to
                # reevaluate this.
                log = (
                    PropertyAuditLog.objects.select_related("organization", "state")
                    .filter(state=property_view.state)
                    .order_by("-id")
                    .first()
                )

                # if checks above pass, create an exact copy of the current state for historical purposes
                if log.name == "Import Creation":
                    # Add new state by removing the existing ID.
                    property_state_data.pop("id")
                    # Remove the import_file_id for the first edit of a new record
                    # If the import file has been deleted and this value remains the serializer won't be valid
                    property_state_data.pop("import_file")
                    new_property_state_serializer = PropertyStateSerializer(data=property_state_data)
                    if new_property_state_serializer.is_valid():
                        # create the new property state, and perform an initial save / moving relationships
                        new_state = new_property_state_serializer.save()

                        # preserve any non-preferred UBIDs from the Import Creation state
                        ubid_models = property_view.state.ubidmodel_set.filter(preferred=False)
                        for ubid_model in ubid_models:
                            new_state.ubidmodel_set.create(
                                ubid=ubid_model.ubid,
                            )

                        # Since we are creating a new relationship when we are manually editing the Properties, then
                        # we need to move the relationships over to the new manually edited record.
                        new_state = self._move_relationships(property_view.state, new_state)
                        new_state.save()

                        # then assign this state to the property view and save the whole view
                        property_view.state = new_state
                        property_view.save()

                        PropertyAuditLog.objects.create(
                            organization=log.organization,
                            parent1=log,
                            parent2=None,
                            parent_state1=log.state,
                            parent_state2=None,
                            state=new_state,
                            name="Manual Edit",
                            description=None,
                            import_filename=log.import_filename,
                            record_type=AUDIT_USER_EDIT,
                        )

                        result.update({"state": new_property_state_serializer.data})
                    else:
                        result.update(
                            {"status": "error", "message": f"Invalid update data with errors: {new_property_state_serializer.errors}"}
                        )
                        return JsonResponse(result, encoder=PintJSONEncoder, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

                # redo assignment of this variable in case this was an initial edit
                property_state_data = PropertyStateSerializer(property_view.state).data

                if "extra_data" in new_property_state_data:
                    property_state_data["extra_data"].update(new_property_state_data["extra_data"])

                property_state_data.update({k: v for k, v in new_property_state_data.items() if k != "extra_data"})

                log = (
                    PropertyAuditLog.objects.select_related("organization", "state")
                    .filter(state=property_view.state)
                    .order_by("-id")
                    .first()
                )

                if log.name in {"Manual Edit", "Manual Match", "System Match", "Merge current state in migration"}:
                    # Convert this to using the serializer to save the data. This will override the previous values
                    # in the state object.

                    # Note: We should be able to use partial update here and pass in the changed fields instead of the
                    # entire state_data.
                    updated_property_state_serializer = PropertyStateSerializer(property_view.state, data=property_state_data)
                    if updated_property_state_serializer.is_valid():
                        # create the new property state, and perform an initial save / moving
                        # relationships
                        updated_property_state_serializer.save()

                        result.update({"state": updated_property_state_serializer.data})

                        # save the property view so that the datetime gets updated on the property.
                        property_view.save()

                        Note.create_from_edit(request.user.id, property_view, new_property_state_data, previous_data)

                        try:
                            with transaction.atomic():
                                merge_count, link_count, view = match_merge_link(
                                    property_view.state,
                                    property_view.property.access_level_instance,
                                    property_view.cycle,
                                )
                        except MergeLinkPairError:
                            return JsonResponse(
                                {
                                    "status": "error",
                                    "message": "This change causes the property to perform a forbidden merge and is thus forbidden",
                                },
                                status=status.HTTP_400_BAD_REQUEST,
                            )

                        result.update(
                            {
                                "view_id": view.id,
                                "match_merged_count": merge_count,
                                "match_link_count": link_count,
                            }
                        )

                        update_derived_data([view.state.id], log.organization_id)

                        return JsonResponse(result, encoder=PintJSONEncoder, status=status.HTTP_200_OK)
                    else:
                        result.update(
                            {"status": "error", "message": f"Invalid update data with errors: {updated_property_state_serializer.errors}"}
                        )
                        return JsonResponse(result, encoder=PintJSONEncoder, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
                else:
                    result = {"status": "error", "message": "Unrecognized audit log name: " + log.name}
                    return JsonResponse(result, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        else:
            return JsonResponse(result, status=status.HTTP_404_NOT_FOUND)

    def _get_property_view_for_property(self, pk, cycle_pk):
        """
        Return a property view based on the property id and cycle
        :param pk: ID of property (not property view)
        :param cycle_pk: ID of the cycle
        :return: dict, property view and status
        """
        try:
            property_view = PropertyView.objects.select_related("property", "cycle", "state").get(
                property_id=pk, cycle_id=cycle_pk, property__organization_id=self.get_organization(self.request)
            )
            result = {"status": "success", "property_view": property_view}
        except PropertyView.DoesNotExist:
            result = {"status": "error", "message": f"property view with property id {pk} does not exist"}
        except PropertyView.MultipleObjectsReturned:
            result = {"status": "error", "message": f"Multiple property views with id {pk}"}
        return result

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("profile_id", required=True, description="ID of a BuildingSync ColumnMappingProfile"),
        ],
        responses={(200, "application/xml"): OpenApiTypes.BINARY},
    )
    @method_decorator(
        [
            has_perm("can_view_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def building_sync(self, request, pk):
        """
        Return BuildingSync representation of the property
        """
        profile_pk = request.GET.get("profile_id")
        org_id = self.get_organization(self.request)
        try:
            profile_pk = int(profile_pk)
            column_mapping_profile = ColumnMappingProfile.objects.get(
                pk=profile_pk,
                organizations__pk=org_id,
                profile_type__in=[ColumnMappingProfile.BUILDINGSYNC_DEFAULT, ColumnMappingProfile.BUILDINGSYNC_CUSTOM],
            )
        except (TypeError, ValueError):
            return JsonResponse(
                {"success": False, "message": "Query param `profile_id` is either missing or invalid"}, status=status.HTTP_400_BAD_REQUEST
            )
        except ColumnMappingProfile.DoesNotExist:
            return JsonResponse(
                {"success": False, "message": f"Cannot find a BuildingSync ColumnMappingProfile with pk={profile_pk}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            property_view = PropertyView.objects.select_related("state").get(pk=pk, cycle__organization_id=org_id)
        except PropertyView.DoesNotExist:
            return JsonResponse(
                {"success": False, "message": f"Cannot match a PropertyView with pk={pk}"}, status=status.HTTP_400_BAD_REQUEST
            )

        bs = BuildingSync()
        # Check if there is an existing BuildingSync XML file to merge
        # Tie-break on id so "latest" selection is deterministic on created ties.
        bs_file = property_view.state.building_files.filter(file_type=BuildingFile.BUILDINGSYNC).order_by("-created", "-id").first()
        if bs_file is not None and os.path.exists(bs_file.file.path):
            try:
                bs.import_file(bs_file.file.path)
            except ParsingError as e:
                return JsonResponse(
                    {"success": False, "message": f"Could not read the stored BuildingSync file: {e}"}, status=status.HTTP_400_BAD_REQUEST
                )

        try:
            xml = bs.export_using_profile(property_view.state, column_mapping_profile.mappings)
        except (ValueError, ParsingError, etree.XPathError) as e:
            # e.g., an xpath of the profile that isn't in the BuildingSync schema, which the profile's author can fix
            logger.warning("BuildingSync export failed (property_view_id=%s): %s", property_view.id, e)
            return JsonResponse(
                {"success": False, "message": f"Could not export the BuildingSync file: {e}"}, status=status.HTTP_400_BAD_REQUEST
            )
        except Exception:
            logger.exception("BuildingSync export failed (property_view_id=%s)", property_view.id)
            return JsonResponse(
                {"success": False, "message": "Could not export the BuildingSync file"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        return _xml_attachment(xml, f"buildingsync_property_{property_view.id}.xml")

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={(200, "application/xml"): OpenApiTypes.BINARY},
    )
    @method_decorator(
        [
            has_perm("can_view_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def hpxml(self, request, pk):
        """
        Return HPXML representation of the property
        """
        org_id = self.get_organization(self.request)
        try:
            property_view = PropertyView.objects.select_related("state").get(pk=pk, cycle__organization_id=org_id)
        except PropertyView.DoesNotExist:
            return JsonResponse({"success": False, "message": f"Cannot match a PropertyView with pk={pk}"})

        hpxml = HPXML()
        # Check if there is an existing BuildingSync XML file to merge
        # Tie-break on id so "latest" selection is deterministic on created ties.
        hpxml_file = property_view.state.building_files.filter(file_type=BuildingFile.HPXML).order_by("-created", "-id").first()
        # otherwise, create a new XML from the record
        if hpxml_file is not None and os.path.exists(hpxml_file.file.path):
            try:
                hpxml.import_file(hpxml_file.file.path)
            except HPXMLError as e:
                return JsonResponse(
                    {"success": False, "message": f"Could not read the stored HPXML file: {e}"}, status=status.HTTP_400_BAD_REQUEST
                )
        return _xml_attachment(hpxml.export(property_view.state), f"hpxml_property_{property_view.id}.xml")

    @extend_schema(
        parameters=[
            AutoSchemaHelper.path_id_field(description="ID of the property view to update"),
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=True, description="ID of the cycle of the property view"),
        ],
        request=AutoSchemaHelper.multipart_body(
            {"file": "file", "file_type": ((BuildingFile.BUILDINGSYNC, "BuildingSync"), (BuildingFile.HPXML, "HPXML"))},
            required=["file", "file_type"],
            description="- file: BuildingSync (or HPXML) file to use\n- file_type: Type of the file",
        ),
        responses={200: UPDATED_PROPERTY_VIEW_RESPONSE},
    )
    @method_decorator(
        [
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["PUT"], parser_classes=(MultiPartParser,))
    def update_with_building_sync(self, request, pk):
        """
        Update an existing PropertyView with a building file. Currently only supports BuildingSync.
        """
        if "file" not in request.FILES:
            return JsonResponse({"success": False, "message": "Must pass file in as a Multipart/Form post"})

        the_file = request.data["file"]
        # reject unprocessable types before the file is stored
        file_type = BuildingFile.str_to_file_type(request.data.get("file_type"))
        if file_type not in BuildingFile.BUILDING_FILE_PARSERS:
            return JsonResponse(
                {"success": False, "status": "error", "message": "file_type must be BuildingSync or HPXML"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        organization_id = self.get_organization(request)
        cycle_id = request.query_params.get("cycle_id", None)

        return self._update_with_building_sync(the_file, file_type, organization_id, cycle_id, pk)

    def batch_update_with_building_sync(self, properties, org_id, cycle_id, progress_key, finish=True):
        """
        Update a list of PropertyViews with a building file. Currently only supports BuildingSync.
        The optional :param finish: is set to False when updating in cycle batches through AuditTemplate._batch_get_city_submission_xml
        """
        progress_data = ProgressData.from_key(progress_key)
        cycle = Cycle.objects.filter(pk=cycle_id, organization=org_id).first()
        if not cycle:
            logger.warning(f"Cycle {cycle_id} does not exist")
            return progress_data.finish_with_error(f"Cycle {cycle_id} does not exist")

        results = {"success": 0, "failure": 0, "data": []}
        for property in properties:
            formatted_time = time.strftime("%Y%m%d_%H%M%S", time.localtime(time.time()))
            blob = ContentFile(property["xml"], name=f"at_{property['matching_field']}_{formatted_time}.xml")
            response = self._update_with_building_sync(blob, 1, org_id, cycle_id, property["property_view"], property["updated_at"])
            response = json.loads(response.content)
            results["success" if response.get("success") else "failure"] += 1
            try:
                view = response["data"]["property_view"]
                view_id = view["id"]
                custom_id_1 = view["state"]["custom_id_1"]
                results["data"].append(
                    {
                        "custom_id_1": custom_id_1,
                        "cycle_id": cycle.id,
                        "cycle_name": cycle.name,
                        "view_id": view_id,
                    }
                )
            except KeyError:
                pass
            progress_data.step("Updating Properties...")

        if finish:
            progress_data.finish_with_success(results)
        else:
            return results

    def _update_with_building_sync(self, the_file, file_type, organization_id, cycle_id, view_id, at_updated=False):
        try:
            cycle = Cycle.objects.get(pk=cycle_id, organization_id=organization_id)
        except Cycle.DoesNotExist:
            return JsonResponse(
                {"success": False, "message": "Cycle ID is missing or Cycle does not exist"}, status=status.HTTP_404_NOT_FOUND
            )
        except ValueError:
            return JsonResponse({"success": False, "message": "Cycle ID must be an integer"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # note that this is a "safe" query b/c we should have already returned
            # if the cycle was not within the user's organization
            property_view = PropertyView.objects.select_related("property", "cycle", "state").get(pk=view_id, cycle_id=cycle_id)
        except PropertyView.DoesNotExist:
            return JsonResponse(
                {"success": False, "status": "error", "message": "property view does not exist"}, status=status.HTTP_404_NOT_FOUND
            )

        p_status = False
        new_pv_state = None
        building_file = BuildingFile.objects.create(
            file=the_file,
            filename=the_file.name,
            file_type=file_type,
        )

        # passing in the existing propertyview allows it to process the buildingsync file and attach it to the
        # existing propertyview.
        p_status, new_pv_state, new_pv_view, messages = building_file.process(organization_id, cycle, property_view=property_view)

        if p_status and new_pv_state:
            if at_updated:
                # Update the propertyView state and parent state with the at_updated
                for state in [building_file.property_state, property_view.state]:
                    state.extra_data.update({"at_updated_at": at_updated})
                    state.save()

                Column.objects.get_or_create(
                    is_extra_data=True,
                    column_name="at_updated_at",
                    display_name="Audit Template Updated",
                    organization=cycle.organization,
                    table_name="PropertyState",
                )

            update_derived_data([new_pv_view.state.id], organization_id)

            return JsonResponse(
                {
                    "success": True,
                    "status": "success",
                    "message": "successfully imported file",
                    "data": {
                        "property_view": PropertyViewAsStateSerializer(new_pv_view).data,
                    },
                }
            )
        else:
            return JsonResponse(
                {"success": False, "status": "error", "message": f"Could not process building file with messages {messages}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @extend_schema(
        parameters=[
            AutoSchemaHelper.path_id_field(description="ID of the property view to update"),
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=True, description="ID of the cycle of the property view"),
            AutoSchemaHelper.query_integer_field(
                "mapping_profile_id", required=True, description="ID of the column mapping profile to use"
            ),
        ],
        request=AutoSchemaHelper.multipart_body(
            {"file": "file"}, required=["file"], description="- file: ESPM property report to use (in XLSX format)"
        ),
        responses={200: UPDATED_PROPERTY_VIEW_RESPONSE},
    )
    @method_decorator(
        [
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["PUT"], parser_classes=(MultiPartParser,))
    def update_with_espm(self, request, pk):
        """Update an existing PropertyView with an exported singular ESPM file."""
        if "file" not in request.FILES:
            return JsonResponse(
                {"success": False, "message": "Must pass file in as a multipart/form-data request"}, status=status.HTTP_400_BAD_REQUEST
            )

        the_file = request.data["file"]
        cycle_pk = request.query_params.get("cycle_id", None)
        org_id = self.get_organization(self.request)
        org_inst = Organization.objects.get(pk=org_id)

        # get mapping profile (ensure it is part of the org)
        mapping_profile_id = request.query_params.get("mapping_profile_id", None)
        if not mapping_profile_id:
            return JsonResponse({"success": False, "message": "Must provide a column mapping profile"}, status=status.HTTP_400_BAD_REQUEST)

        column_mapping_profile = org_inst.columnmappingprofile_set.filter(pk=mapping_profile_id)
        if len(column_mapping_profile) == 0:
            return JsonResponse(
                {"success": False, "message": "Could not find ESPM column mapping profile"}, status=status.HTTP_400_BAD_REQUEST
            )
        elif len(column_mapping_profile) > 1:
            return JsonResponse(
                {"success": False, "message": f"Found multiple ESPM column mapping profiles, found {len(column_mapping_profile)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        column_mapping_profile = column_mapping_profile[0]

        try:
            Cycle.objects.get(pk=cycle_pk, organization_id=org_id)
        except Cycle.DoesNotExist:
            return JsonResponse(
                {"success": False, "message": "Cycle ID is missing or Cycle does not exist"}, status=status.HTTP_404_NOT_FOUND
            )

        try:
            # note that this is a "safe" query b/c we should have already returned
            # if the cycle was not within the user's organization
            property_view = PropertyView.objects.select_related("property", "cycle", "state").get(pk=pk, cycle_id=cycle_pk)
        except PropertyView.DoesNotExist:
            return JsonResponse({"status": "error", "message": "property view does not exist"}, status=status.HTTP_404_NOT_FOUND)

        # create a new "datafile" object to store the file
        import_record, _ = ImportRecord.objects.get_or_create(
            name="Manual ESPM Records",
            owner=request.user,
            last_modified_by=request.user,
            super_organization_id=org_id,
            access_level_instance_id=self.request.access_level_instance_id,
        )

        filename = the_file.name
        path = os.path.join(settings.MEDIA_ROOT, "uploads", filename)

        # Get a unique filename using the get_available_name method in FileSystemStorage
        s = FileSystemStorage()
        path = s.get_available_name(path)

        # verify the directory exists
        if not os.path.exists(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))

        # save the file
        with open(path, "wb+") as temp_file:
            temp_file.writelines(the_file.chunks())

        import_file = ImportFile.objects.create(
            cycle_id=cycle_pk,
            import_record=import_record,
            uploaded_filename=filename,
            file=path,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_RAW][1],
            source_program="PortfolioManager",
            source_program_version="1.0",
        )

        # save the raw data, but do it synchronously in the foreground
        tasks.save_raw_espm_data_synchronous(import_file.pk)

        # verify that there is only one property in the file
        import_file.refresh_from_db()
        if import_file.num_rows != 1:
            return JsonResponse(
                {"success": False, "message": f"File must contain exactly one property, found {import_file.num_rows or 0} properties"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # create the column mappings
        Column.retrieve_mapping_columns(import_file.pk)

        # assign the mappings to the import file id
        Column.create_mappings(column_mapping_profile.mappings, org_inst, request.user, import_file.pk)

        # call the mapping process - but do this in the foreground, not asynchronously.
        tasks.map_data_synchronous(import_file.pk)

        # The data should now be mapped, but since we called the task, we have the IDs of the
        # mapped files, so query for the files.
        new_property_state = PropertyState.objects.filter(
            organization_id=org_id,
            import_file_id=import_file.pk,
            data_state=DATA_STATE_MAPPING,
        )
        if len(new_property_state) == 0:
            return JsonResponse(
                {"success": False, "message": "Could not find newly mapped property state"}, status=status.HTTP_400_BAD_REQUEST
            )
        elif len(new_property_state) > 1:
            return JsonResponse(
                {"success": False, "message": f"Found multiple newly mapped property states, found {len(new_property_state)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        new_property_state = new_property_state[0]

        # retrieve the column merge priorities and then save the update new property state.
        # This is called merge protection on the front end.
        priorities = Column.retrieve_priorities(org_id)
        merged_state = save_state_match(property_view.state, new_property_state, priorities)

        # save the merged state to the latest property view
        property_view.state = merged_state
        property_view.save()

        # now save the meters, need a progress_data object to pass to the tasks, although
        # not used.
        progress_data = ProgressData(
            func_name="meter_import",
            unique_id=import_file.pk,
            organization_id=org_id,
            access_level_instance_id=import_file.access_level_instance.id,
        )
        # -- Start --
        # For now, we are duplicating the methods that are called in the tasks in order
        # to circumvent the celery background task management (i.e., run in foreground)
        try:
            # Portfolio Manager IDs in the file must only link to properties in the user's access level instance (as for
            # other meter imports), and this endpoint only updates the one property
            meters_parser = MetersParser.factory(import_file.local_file, org_id, access_level_instance=import_file.access_level_instance)
            meters_and_readings = [m for m in meters_parser.meter_and_reading_objs if m.get("property_id") == property_view.property_id]
        except SheetDoesNotExistError:
            # the file has no meter sheets
            meters_and_readings = []
        for meter_readings in meters_and_readings:
            _save_pm_meter_usage_data_task(meter_readings, import_file.id, progress_data.key)
        # -- End -- of duplicate (and simplified) meter import methods
        progress_data.delete()

        if merged_state:
            update_derived_data([property_view.state.id], org_id)

            return JsonResponse(
                {
                    "success": True,
                    "status": "success",
                    "message": "successfully updated property with ESPM file",
                    "data": {
                        "status": "success",
                        "property_view": PropertyViewAsStateSerializer(property_view).data,
                    },
                },
                status=status.HTTP_200_OK,
            )
        else:
            return JsonResponse({"status": "error", "message": "Could not process ESPM file"}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.multipart_body(
            {"file": "file", "file_type": InventoryDocument.FILE_TYPES, "category": InventoryDocument.CATEGORIES},
            required=["file"],
            description="- file: Document to upload (.idf, .osm, .docx, .pdf, .xml, .txt or .md; .dxf without a category)\n"
            "- file_type: Type of the document (default: from the file's extension)\n"
            "- category: `Building energy model` (.idf, .osm), `Feasibility Report` (.docx, .pdf), `Audit Report` (.xml, .pdf, "
            ".docx) or `Other` (.txt, .md, .docx, .pdf). Without one, a document is a model, an audit report (.xml) or Other, "
            "by its extension.",
        ),
        responses={200: UPDATED_PROPERTY_VIEW_RESPONSE},
    )
    @action(detail=True, methods=["PUT"], parser_classes=(MultiPartParser,))
    @method_decorator(
        [
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    def upload_inventory_document(self, request, pk):
        """
        Upload an inventory document on a property: a building energy model, a feasibility or audit report, or another document.
        """
        if "file" not in request.FILES:
            return JsonResponse({"success": False, "message": "Must pass file in as a Multipart/Form post"})

        the_file = request.data["file"]
        try:
            FileExtensionValidator(InventoryDocument.ALLOWED_EXTENSIONS)(the_file)
        except ValidationError as e:
            return JsonResponse({"success": False, "message": e.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        file_type = InventoryDocument.str_to_file_type(request.data.get("file_type", "Unknown"))
        if file_type is None:
            names = ", ".join(name for _, name in InventoryDocument.FILE_TYPES)
            return JsonResponse({"success": False, "message": f"file_type must be one of {names}"}, status=status.HTTP_400_BAD_REQUEST)
        if file_type == InventoryDocument.UNKNOWN:
            file_type = InventoryDocument.file_type_of(the_file.name)
        extension = extension_of(the_file.name)
        category = InventoryDocument.str_to_category(request.data.get("category"))
        if category is None:
            names = ", ".join(name for _, name in InventoryDocument.CATEGORIES)
            return JsonResponse({"success": False, "message": f"category must be one of {names}"}, status=status.HTTP_400_BAD_REQUEST)
        if request.data.get("category") in (None, ""):
            # the legacy UI says only the file's type
            category = InventoryDocument.category_of(extension)
        elif problem := InventoryDocument.extensions_problem(category, extension):
            return JsonResponse({"success": False, "message": problem}, status=status.HTTP_400_BAD_REQUEST)
        if problem := upload_problem(the_file, extension):
            return JsonResponse({"success": False, "message": problem}, status=status.HTTP_400_BAD_REQUEST)

        # retrieve property ID from property_view
        org_id = self.get_organization(request)
        property_view = PropertyView.objects.get(pk=pk, cycle__organization_id=org_id)
        property_id = property_view.property.id

        # Save File
        try:
            InventoryDocument.objects.create(
                file=the_file, filename=the_file.name, file_type=file_type, category=category, property_id=property_id
            )
        except Exception:
            logger.exception("Inventory document upload failed (property_view_id=%s)", pk)
            return JsonResponse({"success": False, "message": "Could not save the document"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # The document is saved, so nothing below may say that it is not: the property is only described for the caller
        try:
            described = PropertyViewAsStateSerializer(property_view).data
        except Exception:
            logger.exception("Inventory document saved, but its property could not be described (property_view_id=%s)", pk)
            described = None
        return JsonResponse(
            {"success": True, "status": "success", "message": "successfully imported file", "data": {"property_view": described}}
        )

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"]},
            required=["property_view_ids"],
            description="A list of property view ids to sync with Salesforce",
        ),
        responses={200: AutoSchemaHelper.schema_factory({"success": "boolean", "status": "string", "message": "string"})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def update_salesforce(self, request):
        """
        Update an existing PropertyView's Salesforce Benchmark object.
        Use an array so it can update one or more properties
        """
        if not settings.SEED_SALESFORCE_ENABLED:
            return JsonResponse(
                {"status": "error", "message": "Salesforce is disabled on this deployment"}, status=status.HTTP_403_FORBIDDEN
            )
        org_id = self.get_organization(request)
        ids = request.data.get("property_view_ids", [])

        # filter ids based on request user's ali
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        checked_ids = PropertyView.objects.filter(
            property__organization_id=org_id,
            pk__in=ids,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
        ).values_list("pk", flat=True)

        if not checked_ids:
            # no eligible IDs for this ali
            return JsonResponse({"status": "error", "message": "ID not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            the_status, messages = update_salesforce_properties(org_id, list(checked_ids))
            if not the_status:
                return JsonResponse(
                    {
                        "status": "error",
                        "message": messages,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except Exception as e:
            salesforce_status = getattr(e, "status", None)
            logger.exception(
                "Salesforce building sync request failed (organization_id=%s, property_view_ids=%s, status=%s)",
                org_id,
                list(checked_ids),
                salesforce_status,
            )
            message = f"An exception of type {type(e).__name__} occurred: {e!s}"
            return JsonResponse({"status": "error", "message": message}, status=status.HTTP_400_BAD_REQUEST)

        if the_status:
            message = "successful sync with Salesforce"
            if len(ids) != len(checked_ids):
                message = message + " One or more IDs were not found in SEED and could not be synced"
            return JsonResponse({"success": True, "status": "success", "message": message})
        else:
            return JsonResponse({"status": "error", "message": "failed to sync with Salesforce"}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("file_id", required=True, description="ID of the inventory document to delete"),
        ],
        responses={200: AutoSchemaHelper.schema_factory({"status": "string"})},
    )
    @method_decorator(
        [
            has_perm("can_modify_data"),
            has_hierarchy_access(property_view_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["DELETE"])
    def delete_inventory_document(self, request, pk):
        """
        Deletes an inventory document from a property
        """

        file_id = request.query_params.get("file_id")

        # retrieve property ID from property_view
        org_id = int(self.get_organization(request))
        property_view = PropertyView.objects.get(pk=pk, cycle__organization_id=org_id)
        property_id = property_view.property.id

        try:
            doc_file = InventoryDocument.objects.get(pk=file_id, property_id=property_id)

        # e.g., a file_id that is not an integer
        except (InventoryDocument.DoesNotExist, ValueError):
            return JsonResponse(
                {"status": "error", "message": "Could not find inventory document with pk=" + str(file_id)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # check permissions
        d = Property.objects.filter(organization_id=org_id, pk=property_id)

        if not d.exists():
            return JsonResponse(
                {
                    "status": "error",
                    "message": "user does not have permission to delete the inventory document",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # delete file
        doc_file.delete()
        return JsonResponse({"status": "success"})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"], "access_level_instance_id": "integer"},
            required=["property_view_ids", "access_level_instance_id"],
            description="Properties:\n"
            "- property_view_ids: A list of property view ids to move between alis\n"
            "- access_level_instance_id: Access Level Instance to move properties to",
        ),
        responses={200: AutoSchemaHelper.schema_factory({"success": "boolean", "status": "string", "message": "string"})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
            has_hierarchy_access(body_ali_id="access_level_instance_id"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def move_properties_to(self, request):
        """
        Move properties to a different ali
        """
        org_id = self.get_organization(request)
        ids = request.data.get("property_view_ids", [])
        ali_id = request.data.get("access_level_instance_id", None)

        if not ali_id:
            return JsonResponse({"status": "error", "message": "Target ALI not found"}, status=status.HTTP_404_NOT_FOUND)

        # filter ids based on request user's ali
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        target_ali = AccessLevelInstance.objects.get(pk=ali_id)
        if not target_ali:
            return JsonResponse({"status": "error", "message": "Target ALI not found"}, status=status.HTTP_404_NOT_FOUND)

        checked_ids = PropertyView.objects.filter(
            property__organization_id=org_id,
            pk__in=ids,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
        ).values_list("property_id", flat=True)

        if not checked_ids:
            # no eligible IDs for this ali
            return JsonResponse({"status": "error", "message": "ID not found"}, status=status.HTTP_404_NOT_FOUND)
        if not target_ali:
            return JsonResponse({"status": "error", "message": "Target ALI not found"}, status=status.HTTP_404_NOT_FOUND)

        Property.objects.filter(pk__in=checked_ids).update(access_level_instance_id=target_ali.pk)

        return JsonResponse(
            {
                "success": True,
                "status": "success",
                "message": f"{len(checked_ids)} {'properties' if len(checked_ids) > 1 else 'property'} moved",
            }
        )

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"], "filename": "string"},
            description="Properties:\n"
            "- property_view_ids: IDs of the property views whose latest BuildingSync files are exported\n"
            '- filename: Name of the downloaded file (default is "ExportedData.xlsx")',
        ),
        responses=XLSX_RESPONSE,
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def evaluation_export_to_cts(self, request):
        """
        Download CTS Comprehensive Evaluation Upload Template
        which uses the BAE/BuildingSync workflow
        """
        org_id = self.get_organization(request)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        property_view_ids = request.data.get("property_view_ids", [])

        state_ids = PropertyView.objects.filter(
            property__organization_id=org_id,
            pk__in=property_view_ids,
            property__access_level_instance__lft__gte=access_level_instance.lft,
            property__access_level_instance__rgt__lte=access_level_instance.rgt,
        ).values_list("state_id", flat=True)
        building_files = (
            BuildingFile.objects.filter(property_state_id__in=state_ids)
            .order_by("-property_state")
            .distinct("property_state")
            .values_list("file", flat=True)
        )

        filename = request.data.get("filename", "ExportedData.xlsx")
        response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        with tempfile.TemporaryDirectory() as tmpdir:
            # Since `building_sync_to_cts` takes a filename and not a file object we have to ensure the temp file lock is released before using it (because Windows)
            with tempfile.NamedTemporaryFile(delete=False) as output_file:
                output_filename = Path(output_file.name)

            bsync_files = []
            for i, f in enumerate(building_files):
                new_file = f"{tmpdir}/{i}.xml"
                shutil.copyfile(f"{settings.MEDIA_ROOT}/{f}", new_file)
                bsync_files.append(Path(new_file))

            building_sync_to_cts(bsync_files, output_filename)
            with open(output_filename, "rb") as file:
                xlsx_data = file.read()
            response.write(xlsx_data)

            # Explicitly delete the temp file
            os.remove(output_filename)

        return response

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"]}, description="Properties:\n- property_view_ids: IDs of the property views to export"
        ),
        responses=XLSX_RESPONSE,
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def facility_bps_export_to_cts(self, request):
        """
        Download the CTS Facility Upload Template for Federal BPS
        which uses the SEED-based workflow (not buildingsync)
        """
        # import blank template
        BLANK_CTS_FILE_PATH = Path(__file__).parents[2] / "utils" / "CTS Facility Upload Template.xlsx"
        # CTS template columns contain both text and numeric facility data.
        output_df = pd.read_excel(BLANK_CTS_FILE_PATH, sheet_name="Facility Upload Template", dtype=object)
        old_columns = output_df.columns
        output_df.columns = output_df.loc[0]

        # get relevant property views by view id
        org_id = self.get_organization(request)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        model_views = PropertyView.objects.filter(
            id__in=request.data.get("property_view_ids", []),
            property__organization_id=org_id,
            property__access_level_instance__lft__gte=access_level_instance.lft,
            property__access_level_instance__rgt__lte=access_level_instance.rgt,
        ).select_related("state")
        model_views = model_views.annotate(
            has_electric_meters=Exists(Meter.objects.filter(type=Meter.ELECTRICITY, property=OuterRef("property"))),
            has_water_meters=Exists(Meter.objects.filter(type__in=Meter.WATER_TYPES, property=OuterRef("property"))),
            installation=F("property__access_level_instance__path__Installation"),
        )

        # fill each row
        views_by_installation_code = defaultdict(list)
        for v in model_views:
            installation_code = v.state.extra_data.get("Installation Code")
            views_by_installation_code[installation_code].append(v)

        for i, views in enumerate(views_by_installation_code.values()):
            output_df.loc[3 + i] = _row_from_views(list(views))

        # write back out
        output_df.columns = old_columns

        # build response
        response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = 'attachment; filename="output.xlsx"'
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            write_template_dataframe(output_df, writer, BLANK_CTS_FILE_PATH, "Facility Upload Template", row_to_add_filters=1)
        xlsx_data = output.getvalue()
        response.write(xlsx_data)

        return response

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {"property_view_ids": ["integer"], "values_by_column_id": "object"},
            description="Properties:\n"
            "- property_view_ids: IDs of the property views to update\n"
            "- values_by_column_id: New values keyed by the ID of one of the organization's property columns",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory({"status": "string"}),
            400: AutoSchemaHelper.schema_factory(
                {"status": "string", "message": "string"}, description="`values_by_column_id` has an invalid column ID"
            ),
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["PUT"])
    def batch_update(self, request):
        """
        Batch update several properties
        """
        org_id = self.get_organization(request)
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        try:
            values_by_column_id = {int(column_id): value for column_id, value in request.data.get("values_by_column_id", {}).items()}
        except (AttributeError, TypeError, ValueError):
            values_by_column_id = None
        columns = Column.objects.filter(organization_id=org_id, table_name="PropertyState").in_bulk(values_by_column_id or [])
        if values_by_column_id is None or len(columns) != len(values_by_column_id):
            return JsonResponse(
                {"status": "error", "message": "values_by_column_id must be keyed by the IDs of the organization's property columns"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        property_view_ids = request.data.get("property_view_ids", [])
        property_views = PropertyView.objects.filter(
            id__in=property_view_ids,
            property__access_level_instance__lft__gte=ali.lft,
            property__access_level_instance__rgt__lte=ali.rgt,
            cycle__organization_id=org_id,
        )

        for property_view in property_views:
            state = property_view.state
            for column_id, value in values_by_column_id.items():
                column = columns[column_id]
                if column.is_extra_data:
                    state.extra_data[column.column_name] = value
                else:
                    setattr(state, column.column_name, value)

            state.save()

        return JsonResponse({"status": "success"})


def _row_from_views(views):
    data = {}

    def mode(field, extra_data=False):
        if not extra_data:
            m = pd.Series([getattr(v.state, field) for v in views]).mode()
        else:
            m = pd.Series([v.state.extra_data.get(field) for v in views]).mode()

        return None if len(m) < 1 else m.iloc[0]

    # Facility Status
    data["Facility Status"] = mode("Covered Building (75% Energy Usage)", extra_data=True)
    # Sub-agency Acronym
    data["Sub-agency Acronym"] = mode("Sub-agency Acronym", extra_data=True)
    # Agency Designated Covered Facility ID
    data["Agency Designated Covered Facility ID"] = mode("Installation Code", extra_data=True)
    # Government Owned Facility
    data["Government Owned Facility"] = mode("Government Owned", extra_data=True)
    # Energy Management System Status
    energy_status_string = mode("Energy Management System at Building's Installation", extra_data=True)
    data["Energy Management System Status"] = {
        "Energy Management System Not in Place": 0,
        "Energy Management System in Place": 1,
        "50001Ready": 2,
        "ISO 50001 Certified": 3,
    }.get(energy_status_string, 0)
    # Facility Name
    installation_mode = pd.Series([v.installation for v in views]).mode()
    data["Facility Name"] = None if len(installation_mode) < 1 else installation_mode.iloc[0]
    # City
    data["City"] = mode("Installation City", extra_data=True)
    # State
    data["State"] = mode("Installation State", extra_data=True)
    # Zip Code
    data["Zip Code"] = mode("Installation Postal Code", extra_data=True)
    # Fiscal Year
    data["Fiscal Year"] = next(iter(views)).cycle.end.year
    # Gross Square Footage
    data["Gross Square Footage"] = sum([v.state.gross_floor_area.magnitude for v in views if v.state.gross_floor_area is not None]) / 1000
    # Number of Buildings Metered for Electricity
    data["Number of Buildings Metered for Electricity"] = sum([v.has_electric_meters for v in views])
    # Number of Buildings Metered for Water
    data["Number of Buildings Metered for Water"] = sum([v.has_water_meters for v in views])
    # Annual Facility Energy Use
    data["Annual Facility Energy Use"] = sum([v.state.extra_data.get("Total of Modeled/MDMS Total Energy Usage", 0) for v in views])
    # Annual Facility Water Use
    data["Annual Facility Energy Use"] = sum([v.state.extra_data.get("Sum of Modeled/MDMS Total Water Usage", 0) for v in views])

    return pd.Series(data, dtype=object)


def diffupdate(old, new):
    """Returns lists of fields changed"""
    changed_fields = []
    changed_extra_data = []
    for k, v in new.items():
        if old.get(k, None) != v or k not in old:
            changed_fields.append(k)
    if "extra_data" in changed_fields:
        changed_fields.remove("extra_data")
        changed_extra_data, _ = diffupdate(old["extra_data"], new["extra_data"])
    return changed_fields, changed_extra_data


def update_derived_data(state_ids, org_id):
    derived_columns = DerivedColumn.objects.filter(organization_id=org_id)
    Column.objects.filter(derived_column__in=derived_columns).update(is_updating=True)
    derived_column_ids = list(derived_columns.values_list("id", flat=True))
    update_state_derived_data(property_state_ids=state_ids, derived_column_ids=derived_column_ids)
