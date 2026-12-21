"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import csv

from celery.utils.log import get_task_logger
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action

from seed.data_importer.tasks import do_checks
from seed.decorators import ajax_request
from seed.lib.mcm.cleaners import normalize_unicode_and_characters
from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import Goal, PropertyView, TaxLotView
from seed.models.data_quality import DataQualityCheck
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import PROGRESS_DATA_SCHEMA, AutoSchemaHelper

logger = get_task_logger(__name__)

run_id_field = AutoSchemaHelper.query_integer_field(
    "run_id", True, "Import file ID, or the `progress.unique_id` returned when starting the data quality checks"
)


class DataQualityCheckViewSet(viewsets.ViewSet, OrgMixin):
    """
    Handles Data Quality API operations within Inventory backend.
    (1) Post, wait, get…
    (2) Respond with what changed
    """

    # Remove lookup_field once data_quality_check_id is used and "pk" can be used
    lookup_field = "organization_id"
    lookup_value_regex = r"\d+"
    # allow organization_id path id to be used for authorization (i.e., has_perm)
    authz_org_id_kwarg = "organization_id"

    @extend_schema(
        parameters=[
            AutoSchemaHelper.path_id_field("Organization ID - identifier used to specify a DataQualityCheck", name="organization_id")
        ],
        request=AutoSchemaHelper.json_body(
            {
                "property_view_ids": ["integer"],
                "taxlot_view_ids": ["integer"],
                "goal_id": "integer",
            },
            description="The IDs of the property and tax lot views to perform data quality checks on (views outside"
            " of the organization or the user's access level are ignored), and optionally the ID of a goal to also"
            " run its cross-cycle checks.",
        ),
        responses={
            200: {
                "type": "object",
                "properties": {
                    "num_properties": {"type": "integer"},
                    "num_taxlots": {"type": "integer"},
                    "progress_key": {"type": "string"},
                    "progress": PROGRESS_DATA_SCHEMA,
                },
            },
            404: OpenApiResponse(description="Goal not found in the organization or the user's access level"),
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=True, methods=["POST"])
    def start(self, request, organization_id):
        """
        This API endpoint will create a new data_quality check process in the background,
        on potentially a subset of properties/taxlots, and return back a query key
        """
        body = request.data
        property_view_ids = body.get("property_view_ids", [])
        taxlot_view_ids = body.get("taxlot_view_ids", [])
        goal_id = body.get("goal_id", None)
        access_level_instance = AccessLevelInstance.objects.get(pk=self.request.access_level_instance_id)

        if (
            goal_id
            and not Goal.objects.filter(
                pk=goal_id,
                organization_id=organization_id,
                access_level_instance__lft__gte=access_level_instance.lft,
                access_level_instance__rgt__lte=access_level_instance.rgt,
            ).exists()
        ):
            return JsonResponse({"status": "error", "message": "No such resource."}, status=status.HTTP_404_NOT_FOUND)

        property_state_ids = PropertyView.objects.filter(
            id__in=property_view_ids,
            property__organization_id=organization_id,
            property__access_level_instance__lft__gte=access_level_instance.lft,
            property__access_level_instance__rgt__lte=access_level_instance.rgt,
        ).values_list("state_id", flat=True)
        taxlot_state_ids = TaxLotView.objects.filter(
            id__in=taxlot_view_ids,
            taxlot__organization_id=organization_id,
            taxlot__access_level_instance__lft__gte=access_level_instance.lft,
            taxlot__access_level_instance__rgt__lte=access_level_instance.rgt,
        ).values_list("state_id", flat=True)

        # For now, organization_id is the only key currently used to identify DataQualityChecks.
        # The views and goal were limited to the user's access level instance, so limit the results to it too
        return_value = do_checks(
            organization_id, property_state_ids, taxlot_state_ids, goal_id, access_level_instance_id=access_level_instance.id
        )

        return JsonResponse(
            {
                "num_properties": len(property_state_ids),
                "num_taxlots": len(taxlot_state_ids),
                # TODO #239: Deprecate progress_key from here and just use the 'progress.progress_key'
                "progress_key": return_value["progress_key"],
                "progress": return_value,
            }
        )

    def _get_run_results(self, request):
        """
        Return the cached results of the data quality run given by the `run_id` query parameter, as a tuple of an error
        response (if `run_id` is missing or not an integer) and the results. The results are None if they are not found
        or are outside the user's access level instance, so that the two cases are indistinguishable.
        """
        try:
            run_id = int(request.query_params["run_id"])
        except (KeyError, ValueError):
            return JsonResponse(
                {"status": "error", "message": "must include Import file ID or cache key as an integer run_id"},
                status=status.HTTP_400_BAD_REQUEST,
            ), None

        org_id = self.get_organization(request)
        results, results_ali_id = DataQualityCheck.get_cached_results(run_id, org_id)
        if results is None or results_ali_id is None:
            return None, None

        # Run IDs can be guessed, so only users of the access level instance that the run's records are limited to (see
        # `do_checks`), or of one of its ancestors, can read its results
        results_ali = AccessLevelInstance.objects.filter(pk=results_ali_id, organization_id=org_id).first()
        user_ali = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)
        if results_ali is None or not (user_ali == results_ali or results_ali.is_descendant_of(user_ali)):
            return None, None

        return None, results

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), run_id_field],
        responses={
            (200, "text/csv"): OpenApiTypes.BINARY,
            400: AutoSchemaHelper.schema_factory(
                {"status": "string", "message": "string"}, description="`run_id` is missing or not an integer"
            ),
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=False, methods=["GET"])
    def results_csv(self, request):
        """
        Download a CSV of the results from a data quality run based on either the ID that was
        given during the creation of the data quality task or the ID of the
        import file which had it's records checked.
        Note that it is not related to objects in the database, since the results
        are stored in redis!
        """
        error_response, data_quality_results = self._get_run_results(request)
        if error_response is not None:
            return error_response

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="Data Quality Check Results.csv"'

        writer = csv.writer(response)
        if data_quality_results is None:
            writer.writerow(["Error"])
            writer.writerow(["data quality results not found"])
            return response

        writer.writerow(
            [
                "Table",
                "Address Line 1",
                "PM Property ID",
                "Tax Lot ID",
                "Custom ID",
                "Field",
                "Applied Label",
                "Condition",
                "Error Message",
                "Severity",
            ]
        )

        for row in data_quality_results:
            for result in row["data_quality_results"]:
                writer.writerow(
                    [
                        row["data_quality_results"][0]["table_name"],
                        row["address_line_1"],
                        row.get("pm_property_id", None),
                        row.get("jurisdiction_tax_lot_id", None),
                        row["custom_id_1"],
                        result["formatted_field"],
                        result.get("label", None),
                        result["condition"],
                        # the detailed_message field can have units which has superscripts/subscripts,
                        # so normalize_unicode_and_characters it!
                        normalize_unicode_and_characters(result["detailed_message"]),
                        result["severity"],
                    ]
                )

        return response

    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field(), run_id_field],
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"data": ["object"]},
                description="`data` is the list of checked records with their `data_quality_results`, or null if no"
                " results are found for `run_id` or they are outside the user's access level",
            ),
            400: AutoSchemaHelper.schema_factory(
                {"status": "string", "message": "string"}, description="`run_id` is missing or not an integer"
            ),
        },
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=False, methods=["GET"])
    def results(self, request):
        """
        Return the results of a data quality run based on either the ID that was
        given during the creation of the data quality task or the ID of the
        import file which had it's records checked.
        Note that it is not related to objects in the database, since the results
        are stored in redis!
        """
        error_response, data_quality_results = self._get_run_results(request)
        if error_response is not None:
            return error_response

        return JsonResponse({"data": data_quality_results})
