"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from collections import namedtuple

from django.db import IntegrityError
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from rest_framework import response, status, viewsets
from rest_framework.decorators import action

from seed.decorators import ajax_request
from seed.lib.superperms.orgs.decorators import has_perm
from seed.models import AccessLevelInstance, InventoryGroup, InventoryGroupMapping, Property, PropertyView, TaxLot, TaxLotView
from seed.serializers.inventory_groups import InventoryGroupMappingSerializer
from seed.utils.api import api_endpoint
from seed.utils.api_schema import AutoSchemaHelper

ErrorState = namedtuple("ErrorState", ["status_code", "message"])


class InventoryGroupMappingViewSet(viewsets.ViewSet):
    model = InventoryGroupMapping
    serializer_class = InventoryGroupMappingSerializer
    inventory_models = {"property": Property, "tax_lot": TaxLot}
    # InventoryGroupMapping field of each inventory type
    inventory_fields = {"property": "property", "tax_lot": "taxlot"}

    errors = {
        "disjoint": ErrorState(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "add_group_ids and remove_group_ids cannot contain elements in common"
        ),
        "missing_org": ErrorState(status.HTTP_422_UNPROCESSABLE_ENTITY, "missing organization_id"),
        "invalid_input": ErrorState(
            status.HTTP_400_BAD_REQUEST,
            "inventory_ids, add_group_ids, and remove_group_ids must be lists of IDs, and inventory_type must be property or tax_lot",
        ),
    }

    @staticmethod
    def is_id_list(value):
        return isinstance(value, list) and all(isinstance(item, int) for item in value)

    def combine_group_ids(self, add_group_ids, remove_group_ids):
        """
        Returns set of both added group ids and removed group ids
        """
        return InventoryGroup.objects.filter(pk__in=add_group_ids + remove_group_ids).values("id")

    def group_factory(self, inventory_type, group_id, inventory_id):
        """
        For each inventory id, check org correctness & then match group id with inv id (and prop/taxlot type)
        """
        inventory_model = self.inventory_models[inventory_type]
        inventory_org_id, inventory_ali_id = (
            inventory_model.objects.filter(pk=inventory_id).values_list("organization", "access_level_instance").first()
        )
        group_org_id, group_ali_id = InventoryGroup.objects.filter(pk=group_id).values_list("organization", "access_level_instance").first()

        if inventory_org_id != group_org_id:
            raise IntegrityError(
                f"Group with organization_id={group_org_id} cannot be applied to a record with organization_id={inventory_org_id}."
            )
        elif inventory_ali_id != group_ali_id:
            raise IntegrityError("Access Level mismatch between group and inventory.")
        else:
            create_dict = {"group_id": group_id, f"{self.inventory_fields[inventory_type]}_id": inventory_id}
            return InventoryGroupMapping(**create_dict)

    def get_inventory_id(self, q, inventory_type):
        return getattr(q, f"{self.inventory_fields[inventory_type]}_id")

    def exclude(self, qs, inventory_type, group_ids):
        exclude = {group: [] for group in group_ids}
        for q in qs:
            if q.group_id in group_ids:
                inventory_id = self.get_inventory_id(q, inventory_type)
                exclude[q.group_id].append(inventory_id)
        return exclude

    def add_groups(self, qs, organization_id, inventory_type, inventory_ids, add_group_ids):
        """
        Adds items to groups in GroupMappings and returns list of inventory ids that were added.
        """
        added = []
        if add_group_ids:
            model = InventoryGroupMapping
            inventory_model = self.inventory_models[inventory_type]
            if not inventory_ids:
                # all of the organization's inventory, except what is already in the groups
                inventory_ids = inventory_model.objects.filter(organization_id=organization_id).values_list("pk", flat=True)
                qs = self.get_queryset_for_inventory_type(inventory_type).filter(group_id__in=add_group_ids)
            exclude = self.exclude(qs, inventory_type, add_group_ids)
            new_inventory_groups = [
                self.group_factory(inventory_type, group_id, pk)
                for group_id in add_group_ids
                for pk in inventory_ids
                if pk not in exclude[group_id]
            ]
            model.objects.bulk_create(new_inventory_groups)
            added = [self.get_inventory_id(m, inventory_type) for m in new_inventory_groups]
        return added

    def remove_groups(self, qs, inventory_type, inventory_ids, remove_group_ids):
        """
        Removes items from groups in GroupMappings and returns list of inventory ids that were removed.
        """
        removed = []
        if remove_group_ids:
            if inventory_type == "property":
                rqs = qs.filter(group_id__in=remove_group_ids, property__in=inventory_ids)
                removed = [self.get_inventory_id(q, inventory_type) for q in rqs]
                rqs.delete()
            elif inventory_type == "tax_lot":
                rqs = qs.filter(group_id__in=remove_group_ids, taxlot__in=inventory_ids)
                removed = [self.get_inventory_id(q, inventory_type) for q in rqs]
                rqs.delete()

        return removed

    def filter_by_inventory(self, qs, inventory_type, inventory_ids):
        """
        Returns rows in GroupMapping that match inventory item ids given
        """
        if inventory_type == "property":
            qs = qs.filter(property__in=inventory_ids)
        elif inventory_type == "tax_lot":
            qs = qs.filter(taxlot__in=inventory_ids)
        return qs

    def get_queryset_for_inventory_type(self, inventory_type):
        """
        Returns all rows in GroupMapping of a certain inventory_type.
        """
        if inventory_type == "property":
            mappings = InventoryGroupMapping.objects.filter(property__isnull=False).order_by("group_id")
        else:
            mappings = InventoryGroupMapping.objects.filter(taxlot__isnull=False).order_by("group_id")
        return mappings

    def has_group_access(self, request, organization_id, group_ids):
        """
        Returns whether all groups are in the organization and within the user's access level instance subtree
        """
        group_ids = set(group_ids)
        ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        accessible_groups = InventoryGroup.objects.filter(
            pk__in=group_ids,
            organization_id=organization_id,
            access_level_instance__lft__gte=ali.lft,
            access_level_instance__rgt__lte=ali.rgt,
        )
        return accessible_groups.count() == len(group_ids)

    def get_inventory_ids(self, inventory_type, inventory_ids):
        """
        Takes property_view/taxlot_view ids and returns property/taxlot ids
        """
        ids = []
        if inventory_type == "property":
            ids = PropertyView.objects.filter(pk__in=inventory_ids).order_by("id").values_list("property_id", flat=True)
        else:
            ids = TaxLotView.objects.filter(pk__in=inventory_ids).order_by("id").values_list("taxlot_id", flat=True)
        return ids

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "add_group_ids": {"type": "array", "items": {"type": "integer"}, "default": []},
                    "remove_group_ids": {"type": "array", "items": {"type": "integer"}, "default": []},
                    "inventory_ids": {"type": "array", "items": {"type": "integer"}, "description": "Property or tax lot view IDs"},
                    "inventory_type": {"type": "string", "enum": list(inventory_models)},
                },
                "required": ["inventory_ids", "inventory_type"],
            }
        },
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "num_updated": "integer", "inventory_groups": [{"id": "integer"}]},
                description="inventory_groups lists the added and removed groups",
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
    @action(detail=False, methods=["PUT"])
    def put(self, request):
        """
        Adds or removes group mappings.
        """
        data = request.data if isinstance(request.data, dict) else {}
        add_group_ids = data.get("add_group_ids", [])
        remove_group_ids = data.get("remove_group_ids", [])
        view_ids = data.get("inventory_ids", None)
        inventory_type = data.get("inventory_type", None)
        organization = request.query_params.get("organization_id")
        error = None

        if (
            not isinstance(inventory_type, str)
            or inventory_type not in self.inventory_models
            or not all(self.is_id_list(ids) for ids in (add_group_ids, remove_group_ids, view_ids))
        ):
            error = self.errors["invalid_input"]
        elif not set(add_group_ids).isdisjoint(remove_group_ids):
            error = self.errors["disjoint"]
        elif not organization:
            error = self.errors["missing_org"]
        if error:
            result = {"status": "error", "message": error.message}
            status_code = error.status_code
        elif not self.has_group_access(request, organization, add_group_ids + remove_group_ids):
            return JsonResponse({"status": "error", "message": "No such resource."}, status=status.HTTP_404_NOT_FOUND)
        else:
            # get ids from view_ids
            inventory_ids = self.get_inventory_ids(inventory_type, view_ids)

            qs = self.get_queryset_for_inventory_type(inventory_type)
            qs = self.filter_by_inventory(qs, inventory_type, inventory_ids)

            removed = self.remove_groups(qs, inventory_type, inventory_ids, remove_group_ids)
            try:
                added = self.add_groups(qs, organization, inventory_type, inventory_ids, add_group_ids)
            except IntegrityError as e:
                return JsonResponse({"status": "error", "message": str(e)}, status=status.HTTP_400_BAD_REQUEST)

            num_updated = len(set(added).union(removed))
            groups = self.combine_group_ids(add_group_ids, remove_group_ids)
            result = {"status": "success", "num_updated": num_updated, "inventory_groups": groups}
            status_code = status.HTTP_200_OK
        return response.Response(result, status=status_code)
