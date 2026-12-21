"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging
from datetime import datetime

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.db.models import Count, F, Q, Sum
from django.http import JsonResponse
from django.utils import timezone as django_timezone
from django.utils.decorators import method_decorator
from django.utils.timezone import make_aware
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer
from pint import Quantity
from rest_framework import response, serializers, status
from rest_framework.decorators import action

from seed.filters import ColumnListProfileFilterBackend
from seed.lib.superperms.orgs.decorators import has_hierarchy_access, has_perm
from seed.models import (
    VIEW_LIST_INVENTORY_TYPE,
    VIEW_LIST_PROPERTY,
    VIEW_LIST_TAXLOT,
    AccessLevelInstance,
    Cycle,
    InventoryGroup,
    Meter,
    MeterReading,
    Organization,
    Property,
    PropertyView,
    Service,
    System,
)
from seed.serializers.inventory_groups import InventoryGroupResponseSerializer, InventoryGroupSerializer
from seed.serializers.meters import MeterSerializer
from seed.utils.api import OrgMixin
from seed.utils.api_schema import AutoSchemaHelper, UnenvelopedResponse, extend_schema_org_query_param
from seed.utils.meters import PropertyMeterReadingsExporter, update_meter_connection
from seed.utils.viewsets import ModelViewSetWithoutPatch, SEEDOrgNoPatchOrOrgCreateModelViewSet

logger = logging.getLogger(__name__)

# The legacy UI sends property/tax_lot and the Angular app sends properties/taxlots
FILTER_INVENTORY_TYPES = {
    "property": VIEW_LIST_PROPERTY,
    "properties": VIEW_LIST_PROPERTY,
    "tax_lot": VIEW_LIST_TAXLOT,
    "taxlots": VIEW_LIST_TAXLOT,
}


@extend_schema_view(
    list=extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_enum_field(
                "inventory_type",
                "Only return groups of this inventory type",
                [name for _, name in VIEW_LIST_INVENTORY_TYPE],
                required=False,
            ),
        ],
        responses=InventoryGroupResponseSerializer(many=True),
    ),
    create=extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()], responses={201: InventoryGroupResponseSerializer}),
    update=extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()], responses=InventoryGroupResponseSerializer),
    destroy=extend_schema_org_query_param,
)
@method_decorator(
    [
        has_perm("requires_viewer"),
    ],
    name="list",
)
@method_decorator(
    [
        has_perm("requires_member"),
        has_hierarchy_access(body_ali_id="access_level_instance"),
    ],
    name="create",
)
@method_decorator(
    [
        has_perm("requires_member"),
        has_hierarchy_access(body_ali_id="access_level_instance"),
    ],
    name="update",
)
@method_decorator(
    [
        has_perm("requires_member"),
    ],
    name="destroy",
)
class InventoryGroupViewSet(ModelViewSetWithoutPatch, OrgMixin):
    serializer_class = InventoryGroupSerializer
    model = InventoryGroup
    filter_backends = (ColumnListProfileFilterBackend,)
    pagination_class = None

    def get_queryset(self):
        groups = InventoryGroup.objects.filter(organization=self.get_organization(self.request))

        access_level_instance_id = getattr(self.request, "access_level_instance_id", None)
        if access_level_instance_id:
            access_level_instance = AccessLevelInstance.objects.get(pk=access_level_instance_id)
            groups = groups.filter(
                access_level_instance__lft__gte=access_level_instance.lft, access_level_instance__rgt__lte=access_level_instance.rgt
            )

        return groups.order_by("name").distinct()

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_enum_field(
                "inventory_type", "Inventory type of the groups", ["property", "tax_lot", "properties", "taxlots"]
            ),
        ],
        request=AutoSchemaHelper.json_body(
            {"selected": ["integer"]},
            description="selected: optional property or tax lot IDs (matching inventory_type); only groups containing one of"
            " them are returned ([] returns all groups of that type)",
        ),
        responses={200: InventoryGroupResponseSerializer(many=True)},
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def filter(self, request):
        """Return the groups of an inventory type, optionally limited to those containing the selected inventory"""
        inventory_type = FILTER_INVENTORY_TYPES.get(request.query_params.get("inventory_type"))
        if inventory_type is None:
            return JsonResponse(
                {"status": "error", "message": "inventory_type must be property or tax_lot"}, status=status.HTTP_400_BAD_REQUEST
            )
        selected = (request.data.get("selected") if isinstance(request.data, dict) else None) or []
        if not isinstance(selected, list) or not all(isinstance(inventory_id, int) for inventory_id in selected):
            return JsonResponse({"status": "error", "message": "selected must be a list of IDs"}, status=status.HTTP_400_BAD_REQUEST)

        groups = self.get_queryset().filter(inventory_type=inventory_type)
        if selected:
            if inventory_type == VIEW_LIST_PROPERTY:
                groups = groups.filter(group_mappings__property_id__in=selected)
            else:
                groups = groups.filter(group_mappings__taxlot_id__in=selected)
        return response.Response(InventoryGroupSerializer(groups.distinct(), many=True).data)

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses=inline_serializer(
            "InventoryGroupEnvelope", {"status": serializers.CharField(), "data": InventoryGroupResponseSerializer()}
        ),
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="pk"),
        ]
    )
    def retrieve(self, request, pk):
        org_id = self.get_organization(self.request)

        try:
            org = Organization.objects.get(pk=org_id)
        except Organization.DoesNotExist:
            return JsonResponse(
                {"status": "error", "message": f"organization with id {org_id} does not exist"}, status=status.HTTP_404_NOT_FOUND
            )

        group = InventoryGroup.objects.filter(organization_id=org.id, pk=pk).first()
        data = InventoryGroupSerializer(group).data

        return JsonResponse(
            {
                "status": "success",
                "data": data,
            }
        )

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=True, description="Cycle ID"),
        ],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "status": "string",
                    "data": {
                        "Gross Floor Area": "number",
                        "Site EUI": "number",
                        "Views Count": "integer",
                        "Views Missing Site EUI": "integer",
                        "Views Missing Gross Floor Area": "integer",
                        "importing_total": "object",
                        "exporting_total": "object",
                    },
                },
                description="importing_total and exporting_total map meter types to the cycle's total readings",
            )
        },
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def dashboard(self, request, pk):
        cycle = Cycle.objects.get(pk=request.query_params.get("cycle_id"))

        # add view based info
        views = PropertyView.objects.filter(property__group_mappings__group=pk, cycle_id=cycle.id)
        view_data = views.aggregate(
            gross_floor_area=Sum("state__gross_floor_area"),
            site_eui=Sum("state__site_eui"),
            number_of_view=Count("id"),
            number_of_view_missing_site_eui=Count("id", filter=Q(state__site_eui__isnull=True)),
            number_of_view_missing_gross_floor_area=Count("id", filter=Q(state__gross_floor_area__isnull=True)),
        )
        if isinstance(view_data["gross_floor_area"], Quantity):
            view_data["gross_floor_area"] = int(view_data["gross_floor_area"].to_base_units().magnitude)
        if isinstance(view_data["site_eui"], Quantity):
            view_data["site_eui"] = int(view_data["site_eui"].to_base_units().magnitude)

        # calculate total export / import
        group_meters = Meter.objects.filter(Q(system__group_id=pk) | Q(property__group_mappings__group_id=pk))

        # make cycle start/end timezone aware to query MeterReading table
        the_tz = django_timezone.get_default_timezone()
        start_time = make_aware(datetime.combine(cycle.start, datetime.min.time()), timezone=the_tz)
        end_time = make_aware(datetime.combine(cycle.end, datetime.min.time()), timezone=the_tz)

        importing_meters = group_meters.filter(connection_type=Meter.IMPORTED)
        importing_readings = MeterReading.objects.filter(meter__in=importing_meters, start_time__gte=start_time, end_time__lte=end_time)
        importing_total = (
            importing_readings.annotate(type=F("meter__type")).values("type").annotate(total=Sum("reading")).values("type", "total")
        )
        importing_total = {Meter.ENERGY_TYPE_BY_METER_TYPE[d["type"]]: d["total"] for d in importing_total}

        exporting_meters = group_meters.filter(connection_type=Meter.EXPORTED)
        exporting_readings = MeterReading.objects.filter(meter__in=exporting_meters, start_time__gte=start_time, end_time__lte=end_time)
        exporting_total = (
            exporting_readings.annotate(type=F("meter__type")).values("type").annotate(total=Sum("reading")).values("type", "total")
        )
        exporting_total = {Meter.ENERGY_TYPE_BY_METER_TYPE[d["type"]]: d["total"] for d in exporting_total}

        readable_data = {
            "Gross Floor Area": view_data["gross_floor_area"],
            "Site EUI": view_data["site_eui"],
            "Views Count": view_data["number_of_view"],
            "Views Missing Site EUI": view_data["number_of_view_missing_site_eui"],
            "Views Missing Gross Floor Area": view_data["number_of_view_missing_gross_floor_area"],
            "importing_total": importing_total,
            "exporting_total": exporting_total,
        }
        return JsonResponse({"status": "success", "data": readable_data})

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=True, description="Cycle ID"),
            AutoSchemaHelper.query_enum_field("meter_type", "Meter type", list(Meter.ENERGY_TYPE_BY_METER_TYPE.values())),
        ],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "data": [{"from": "string", "to": "string", "flow": "number"}]},
                description="Flows of the meter type between the group's systems, properties, and the outside",
            )
        },
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def dashboard_sankey(self, request, pk):
        cycle = Cycle.objects.get(pk=request.query_params.get("cycle_id"))

        # get org property_display_field
        org_id = self.get_organization(self.request)
        try:
            org = Organization.objects.get(pk=org_id)
        except Organization.DoesNotExist:
            return JsonResponse(
                {"status": "error", "message": f"organization with id {org_id} does not exist"}, status=status.HTTP_404_NOT_FOUND
            )
        property_display_field = org.property_display_field

        # this is the meter type name passed in here
        meter_type = request.query_params.get("meter_type")
        # find the meter type ID (the key in Meter.ENERGY_TYPE_BY_METER_TYPE) that corresponds to the meter type name
        meter_type_id = [k for k, v in Meter.ENERGY_TYPE_BY_METER_TYPE.items() if v == meter_type]
        if not meter_type_id:
            return JsonResponse({"status": "error", "message": f"Invalid meter type {meter_type}"}, status=status.HTTP_400_BAD_REQUEST)
        meter_type_id = meter_type_id[0]

        # make cycle start/end timezone aware to query MeterReading table
        the_tz = django_timezone.get_default_timezone()
        start_time = make_aware(datetime.combine(cycle.start, datetime.min.time()), timezone=the_tz)
        end_time = make_aware(datetime.combine(cycle.end, datetime.min.time()), timezone=the_tz)

        def _get_sankey_data_for_system(system, meter_type_id, cycle):
            system_meters = Meter.objects.filter(system=system, type=meter_type_id).annotate(
                flow=Sum(
                    "meter_readings__reading",
                    filter=Q(meter_readings__end_time__lte=end_time, meter_readings__start_time__gte=start_time),
                )
            )

            data = []
            for meter in system_meters:
                if meter.connection_type == Meter.IMPORTED:
                    data.append({"from": "outside", "to": f"system {system.name}", "flow": meter.flow})
                elif meter.connection_type == Meter.EXPORTED:
                    data.append({"from": f"system {system.name}", "to": "outside", "flow": meter.flow})
                elif meter.connection_type == Meter.RECEIVING_SERVICE:
                    data.append({"from": f"system {meter.service.system.name}", "to": f"system {system.name}", "flow": meter.flow})
                elif meter.connection_type == Meter.RETURNING_TO_SERVICE:
                    data.append({"from": f"system {system.name}", "to": f"system {meter.service.system.name}", "flow": meter.flow})
                elif meter.connection_type in {Meter.TOTAL_TO_USERS, Meter.TOTAL_FROM_USERS}:
                    # ???
                    pass

            return data

        def _get_sankey_data_for_property(property_, meter_type_id, cycle, property_display_field):
            property_meters = Meter.objects.filter(property=property_, type=meter_type_id).annotate(
                flow=Sum(
                    "meter_readings__reading",
                    filter=Q(meter_readings__end_time__lte=end_time, meter_readings__start_time__gte=start_time),
                )
            )

            data = []
            for meter in property_meters:
                # first retrieve the property state of the property for this cycle to get the display name
                property_display_name = f"property {property_.id}"
                property_view = PropertyView.objects.filter(property=property_, cycle=cycle).first()
                if property_view:
                    state = property_view.state
                    if state.default_display_value():
                        property_display_name = state.default_display_value()

                if meter.connection_type == Meter.IMPORTED:
                    data.append({"from": "outside", "to": property_display_name, "flow": meter.flow})
                elif meter.connection_type == Meter.EXPORTED:
                    data.append({"from": property_display_name, "to": "outside", "flow": meter.flow})
                elif meter.connection_type == Meter.RECEIVING_SERVICE:
                    data.append({"from": f"system {meter.service.system.name}", "to": property_display_name, "flow": meter.flow})
                elif meter.connection_type == Meter.RETURNING_TO_SERVICE:
                    data.append({"from": property_display_name, "to": f"system {meter.service.system.name}", "flow": meter.flow})
                elif meter.connection_type in {Meter.TOTAL_TO_USERS, Meter.TOTAL_FROM_USERS}:
                    # ???
                    pass

            return data

        data = []
        for system in System.objects.filter(group_id=pk):
            data.extend(_get_sankey_data_for_system(system, meter_type_id, cycle))

        for property in Property.objects.filter(group_mappings__group_id=pk):
            data.extend(_get_sankey_data_for_property(property, meter_type_id, cycle, property_display_field))

        return JsonResponse({"status": "success", "data": data})

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "data": [{"property_id": "integer", "property_display_name": "string"}]}
            )
        },
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["GET"])
    def properties(self, request, pk):
        views = PropertyView.objects.filter(property__group_mappings__group=pk).distinct("property")

        return JsonResponse(
            {
                "status": "success",
                "data": [{"property_id": view.property_id, "property_display_name": view.state.default_display_value()} for view in views],
            }
        )

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request={
            "application/json": {
                "type": "object",
                "properties": {"interval": {"type": "string", "enum": ["Exact", "Month", "Year"], "default": "Exact"}},
            }
        },
        responses={200: AutoSchemaHelper.schema_factory({"status": "string", "data": {"readings": ["object"], "column_defs": ["object"]}})},
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="pk"),
        ]
    )
    @action(detail=True, methods=["POST"])
    def meter_usage(self, request, pk):
        """
        Returns meter usage for a group
        """
        org_id = self.get_organization(request)
        interval = request.data.get("interval", "Exact")

        meters = Meter.objects.filter(Q(system__group_id=pk) | Q(property__group_mappings__group_id=pk))
        exporter = PropertyMeterReadingsExporter(meters, org_id)
        data = exporter.readings_and_column_defs(interval)

        # Remove duplicate dicts by converting to a set of tuples, then back to dicts
        data["column_defs"] = [dict(t) for t in {tuple(d.items()) for d in data["column_defs"]}]
        # make sure start_time and end_time are the first entries in the column defs
        start_col = next((col for col in data["column_defs"] if col["field"] == "start_time"), None)
        end_col = next((col for col in data["column_defs"] if col["field"] == "end_time"), None)
        if start_col:
            data["column_defs"].remove(start_col)
            data["column_defs"].insert(0, start_col)
        if end_col:
            data["column_defs"].remove(end_col)
            data["column_defs"].insert(1, end_col)
        return JsonResponse({"status": "success", "data": data})


@extend_schema(
    parameters=[
        AutoSchemaHelper.query_org_id_field(),
        AutoSchemaHelper.path_id_field("Inventory group ID", name="inventory_group_pk"),
    ]
)
@method_decorator(
    [
        has_perm("requires_viewer"),
        has_hierarchy_access(inventory_group_id_kwarg="inventory_group_pk"),
    ],
    name="retrieve",
)
@method_decorator(
    [
        has_perm("requires_member"),
        has_hierarchy_access(inventory_group_id_kwarg="inventory_group_pk"),
    ],
    name="destroy",
)
class InventoryGroupMetersViewSet(SEEDOrgNoPatchOrOrgCreateModelViewSet):
    model = Meter
    serializer_class = MeterSerializer
    pagination_class = None

    def get_queryset(self):
        inventory_group_pk = self.kwargs.get("inventory_group_pk", None)

        try:
            group = InventoryGroup.objects.get(pk=inventory_group_pk)
            group = InventoryGroupSerializer(group).data
        except ObjectDoesNotExist:
            return Meter.objects.none()

        # taxlots do not support meters
        if group["inventory_type"] != "Property":
            return Meter.objects.none()

        return Meter.objects.filter(
            Q(property_id__in=group["inventory_list"]) | Q(system__group_id=inventory_group_pk),
            Q(service__isnull=True) | Q(service__system__group_id=inventory_group_pk),
        )

    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="inventory_group_pk"),
        ]
    )
    def list(self, request, inventory_group_pk):
        """
        Return meters for a group
        """
        meters = self.get_queryset()
        data = MeterSerializer(meters, many=True).data

        return JsonResponse({"status": "success", "data": data})

    @extend_schema(
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "connection_config": {
                        "type": "object",
                        "properties": {
                            "service_id": {"type": "integer", "nullable": True, "description": "Omit or null to disconnect from a service"},
                            "direction": {"type": "string", "enum": ["imported", "exported"]},
                            "use": {"type": "string", "enum": ["outside", "using", "offering"], "default": "outside"},
                        },
                        "required": ["direction"],
                    },
                },
            }
        },
        responses={200: AutoSchemaHelper.schema_factory("object", description="An empty object")},
    )
    @method_decorator(
        [
            has_perm("can_modify_data"),
            has_hierarchy_access(inventory_group_id_kwarg="inventory_group_pk"),
        ]
    )
    def update(self, request, inventory_group_pk, pk):
        meter = self.get_queryset().filter(pk=pk).first()
        if meter is None:
            return JsonResponse({"status": "error", "message": "No such resource."}, status=status.HTTP_404_NOT_FOUND)
        alias = request.data.get("alias")
        connection_config = request.data.get("connection_config")

        try:
            if alias:
                meter.alias = alias
                meter.save()
            if connection_config:
                update_meter_connection(meter, connection_config)
        except IntegrityError as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Service.DoesNotExist:
            return JsonResponse({"status": "error", "message": "No such service."}, status=status.HTTP_400_BAD_REQUEST)

        return JsonResponse({}, status=status.HTTP_200_OK)

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {
                "type": Meter.ENERGY_TYPES,
                "alias": "string",
                "source_id": "string",
                "system_id": "integer",
                "property_id": "integer",
                "scenario_id": "integer",
                "is_virtual": "boolean",
            },
            required=["type"],
            description="Creates a manually entered, imported meter on one of the group's systems or properties",
        ),
        # returned as a bare `JsonResponse`, bypassing the SEED envelope
        responses={200: UnenvelopedResponse(MeterSerializer)},
    )
    @method_decorator(
        [
            has_perm("requires_viewer"),
            has_hierarchy_access(inventory_group_id_kwarg="inventory_group_pk"),
        ]
    )
    def create(self, request, inventory_group_pk):
        meter_serializer = MeterSerializer(
            data={
                **request.data,
                "connection_type": "Imported",
                "source": "Manual Entry",
            },
            context={"request": request},
        )

        if not meter_serializer.is_valid():
            return JsonResponse(
                {
                    "status": "error",
                    "errors": meter_serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # meters can only be added to the group's own properties and systems
        group = InventoryGroup.objects.get(pk=inventory_group_pk)
        property_id = meter_serializer.validated_data.get("property_id")
        system_id = meter_serializer.validated_data.get("system_id")
        if (property_id and not group.group_mappings.filter(property_id=property_id).exists()) or (
            system_id and not group.systems.filter(pk=system_id).exists()
        ):
            return JsonResponse({"status": "error", "message": "No such resource."}, status=status.HTTP_404_NOT_FOUND)

        meter = meter_serializer.save()
        data = MeterSerializer(meter).data
        return JsonResponse(data)
