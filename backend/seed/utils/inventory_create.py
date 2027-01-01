"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from typing import Any

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException
from django.db import DataError, transaction
from django.http import JsonResponse
from rest_framework import status

from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import (
    AUDIT_USER_CREATE,
    MERGE_STATE_NEW,
    Column,
    Cycle,
    PropertyAuditLog,
    TaxLotAuditLog,
    TaxLotProperty,
)
from seed.serializers.pint import PintJSONEncoder
from seed.serializers.properties import PropertyStatePromoteWritableSerializer, PropertyViewSerializer
from seed.serializers.taxlots import TaxLotStatePromoteWritableSerializer, TaxLotViewSerializer

# state table, state serializer, audit log, and view serializer of each inventory type
INVENTORY_TYPES = {
    "property": ("PropertyState", PropertyStatePromoteWritableSerializer, PropertyAuditLog, PropertyViewSerializer),
    "taxlot": ("TaxLotState", TaxLotStatePromoteWritableSerializer, TaxLotAuditLog, TaxLotViewSerializer),
}

# what values that the serializers let through raise when converted or saved: numbers and dates that are too large, malformed or
# non-polygon footprints, characters that JSON columns can't store, and UBIDs outside the valid coordinates
INVALID_VALUE_ERRORS = (AssertionError, DataError, GDALException, GEOSException, OverflowError, TypeError)


def _error(message, status_code=status.HTTP_400_BAD_REQUEST):
    return JsonResponse({"status": "error", "message": message}, status=status_code)


def _create_view(inventory_type, state_data, cycle, access_level_instance):
    """Create a state from the given fields, and promote it to a view. Raises a ValueError if the fields are invalid."""
    table_name, serializer_class, audit_log, _ = INVENTORY_TYPES[inventory_type]
    org_id = cycle.organization_id

    # extra data fields that do not match existing columns will not be imported
    extra_data_columns = set(
        Column.objects.filter(organization_id=org_id, table_name=table_name, is_extra_data=True, derived_column_id=None).values_list(
            "column_name", flat=True
        )
    )
    serializer = serializer_class(
        data={
            # set empty strings to None
            **{key: None if val == "" else val for key, val in state_data.items()},
            "extra_data": {key: val for key, val in (state_data.get("extra_data") or {}).items() if key in extra_data_columns},
            "organization_id": org_id,
            "raw_access_level_instance_id": access_level_instance.id,
        }
    )
    try:
        if not serializer.is_valid():
            raise ValueError("; ".join(f"{field}: {' '.join(map(str, errors))}" for field, errors in serializer.errors.items()))
        state = serializer.save()
    except INVALID_VALUE_ERRORS as e:
        raise ValueError(e) from e
    # saving also decodes the location of a UBID
    state.refresh_from_db()
    # set `merge_state` to new, rather than unknown
    state.merge_state = MERGE_STATE_NEW

    audit_log.objects.create(
        organization_id=org_id,
        state=state,
        name="Import Creation",
        description="Creation from API",
        record_type=AUDIT_USER_CREATE,
    )
    return state.promote(cycle)


def create_inventory(request, org_id, inventory_type):
    """
    Create a property or tax lot in a cycle. With `related_state`, also create a record of the other type in the same
    cycle and access level instance, and pair the two: either both are created or neither is.
    """
    data = request.data if isinstance(request.data, dict) else {}
    related_type = "taxlot" if inventory_type == "property" else "property"
    states: dict[str, Any] = {inventory_type: data.get("state"), related_type: data.get("related_state")}
    parameters = {inventory_type: "state", related_type: "related_state"}

    if data.get("cycle_id") is None:
        return _error("Missing required parameter cycle_id")
    if states[inventory_type] is None:
        return _error("Missing required parameter state")
    if states[related_type] is None:
        del states[related_type]

    for name, state in states.items():
        if not isinstance(state, dict) or not isinstance(state.get("extra_data") or {}, dict):
            return _error(f"Invalid {parameters[name]}")

    # the new record belongs to the user's access level instance, or to one below it
    user_ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
    ali = user_ali
    if (ali_id := data.get("access_level_instance_id")) is not None:
        try:
            ali = AccessLevelInstance.objects.filter(pk=ali_id).first()
        except (OverflowError, TypeError, ValueError):
            return _error("Invalid access_level_instance_id")
        if ali is None or not (ali == user_ali or ali.is_descendant_of(user_ali)):
            return _error("No such resource.", status.HTTP_404_NOT_FOUND)

    if any(state.get("organization_id", org_id) != org_id for state in states.values()):
        return _error("State organization_id does not match request organization_id")

    try:
        cycle = Cycle.objects.get(pk=data["cycle_id"], organization_id=org_id)
    except (Cycle.DoesNotExist, OverflowError, TypeError, ValueError):
        return _error("Invalid cycle_id")

    views = {}
    try:
        with transaction.atomic():
            for name, state in states.items():
                views[name] = _create_view(name, state, cycle, ali)
            if related_type in views:
                TaxLotProperty.objects.create(cycle=cycle, property_view=views["property"], taxlot_view=views["taxlot"])
    except ValueError as e:
        # the state that failed is the first one without a view
        failed = next(name for name in states if name not in views)
        return _error(f"Invalid {parameters[failed]}: {e!s}")

    view = views[inventory_type]
    view_serializer = INVENTORY_TYPES[inventory_type][-1]
    return JsonResponse(
        {
            "status": "success",
            f"{inventory_type}_view_id": view.id,
            f"{inventory_type}_state_id": view.state_id,
            f"{inventory_type}_id": getattr(view, f"{inventory_type}_id"),
            "related_view_id": views[related_type].id if related_type in views else None,
            "view": view_serializer(view).data,
        },
        encoder=PintJSONEncoder,
        status=status.HTTP_201_CREATED,
    )
