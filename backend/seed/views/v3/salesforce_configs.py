"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from copy import deepcopy

import django.core.exceptions
from django.conf import settings
from django.db import IntegrityError
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema, extend_schema_serializer
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied

from seed.decorators import ajax_request, require_organization_id
from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.models import Organization
from seed.models import StatusLabel as Label
from seed.models.columns import Column
from seed.models.salesforce_configs import SalesforceConfig
from seed.serializers.salesforce_configs import SalesforceConfigSerializer
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper, extend_schema_org_query_param
from seed.utils.salesforce import (
    CREDENTIAL_NAMES,
    auto_sync_salesforce_properties,
    check_salesforce_connection,
    retrieve_connection_params,
    schedule_sync,
)
from seed.utils.salesforce_domain import InvalidMyDomainURLError, normalize_my_domain_url


def _in_org(queryset, pk):
    """Whether `pk` identifies a record in the (organization-scoped) `queryset`; invalid ids are not in it"""
    try:
        return queryset.filter(pk=pk).exists()
    except (TypeError, ValueError):
        return False


def _validate_data(data, org_id):
    msgs = []

    labels = Label.objects.filter(super_organization_id=org_id)
    for item in ["indication_label", "violation_label", "compliance_label"]:
        label_id = data.get(item)
        if label_id and not _in_org(labels, label_id):
            msgs.append(f"the selected {item.replace('_', ' ')} does not belong to this organization")

    columns = Column.objects.filter(organization_id=org_id)
    column_names = [
        "seed_benchmark_id_column",
        "contact_email_column",
        "contact_name_column",
        "account_name_column",
        "data_admin_email_column",
        "data_admin_name_column",
        "data_admin_account_name_column",
    ]
    for item in column_names:
        c_id = data.get(item)
        if c_id and not _in_org(columns, c_id):
            msgs.append("The selected column for " + item + " does not belong to this organization")

    return bool(msgs), msgs


def _normalized_my_domain_url(value):
    """The canonical My Domain URL, or None for an invalid one"""
    try:
        return normalize_my_domain_url(value)
    except InvalidMyDomainURLError:
        return None


def _connection_params(data, org_id):
    """
    The connection parameters to test from submitted (possibly unsaved) credentials. A blank consumer secret means
    the stored one, which is only used with the stored My Domain URL and consumer key so that it's never sent anywhere
    else. Returns the parameters and an error message (or None).
    """
    params = {}
    for key, name in CREDENTIAL_NAMES.items():
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            return None, f"The {name} must be text."
        params[key] = (value or "").strip()

    stored = retrieve_connection_params(org_id)
    if params["consumer_secret"] or not stored.get("consumer_secret"):
        return params, None

    my_domain_url = _normalized_my_domain_url(params["my_domain_url"])
    if my_domain_url is None:
        # testing reports the invalid or missing URL
        return params, None
    if my_domain_url != _normalized_my_domain_url(stored["my_domain_url"]) or params["consumer_key"] != stored["consumer_key"]:
        return None, "Enter the consumer secret to test a changed Salesforce My Domain URL or consumer key."
    params["consumer_secret"] = stored["consumer_secret"]
    return params, None


# Writable `SalesforceConfigSerializer` fields (the organization is always taken from the query string)
SALESFORCE_CONFIG_FIELDS = {
    "indication_label": "integer",
    "violation_label": "integer",
    "compliance_label": "integer",
    "account_rec_type": "string",
    "contact_rec_type": "string",
    "last_update_date": "datetime",
    "unique_benchmark_id_fieldname": "string",
    "seed_benchmark_id_column": "integer",
    "my_domain_url": "string",
    "consumer_key": "string",
    "consumer_secret": "string",
    "cycle_fieldname": "string",
    "status_fieldname": "string",
    "labels_fieldname": "string",
    "contact_email_column": "integer",
    "contact_name_column": "integer",
    "account_name_column": "integer",
    "default_contact_account_name": "string",
    "data_admin_name_column": "integer",
    "data_admin_email_column": "integer",
    "data_admin_account_name_column": "integer",
    "data_admin_contact_fieldname": "string",
    "default_data_admin_account_name": "string",
    "logging_email": "string",
    "benchmark_contact_fieldname": "string",
    "update_at_hour": "integer",
    "update_at_minute": "integer",
    "delete_label_after_sync": "boolean",
}
# All but `delete_label_after_sync` accept null (e.g., to clear a label, column, or the sync schedule). A blank or null
# `consumer_secret` keeps the stored secret, which is never returned (see `consumer_secret_configured`).
SALESFORCE_CONFIG_BODY = AutoSchemaHelper.json_body(SALESFORCE_CONFIG_FIELDS)
SALESFORCE_CONFIG_BODY["application/json"]["properties"] = {
    name: prop if name == "delete_label_after_sync" else {**prop, "nullable": True}
    for name, prop in SALESFORCE_CONFIG_BODY["application/json"]["properties"].items()
}

timezone_param = AutoSchemaHelper.query_string_field(
    "timezone", required=False, description="Timezone of update_at_hour/update_at_minute (defaults to the server timezone)"
)


class SalesforceConfigResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    salesforce_config = SalesforceConfigSerializer()


@extend_schema_serializer(many=False)
class SalesforceConfigListResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    salesforce_configs = SalesforceConfigSerializer(many=True)


@extend_schema_org_query_param
class SalesforceConfigViewSet(viewsets.ViewSet, OrgMixin):
    serializer_class = SalesforceConfigSerializer
    model = SalesforceConfig

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not settings.SEED_SALESFORCE_ENABLED:
            raise PermissionDenied("Salesforce is disabled on this deployment")

    @extend_schema(responses={200: SalesforceConfigListResponseSerializer})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    def list(self, request):
        organization_id = self.get_organization(request)
        salesforce_configs = SalesforceConfig.objects.filter(organization=organization_id)

        s_data = SalesforceConfigSerializer(salesforce_configs, many=True).data

        return JsonResponse({"status": "success", "salesforce_configs": s_data}, status=status.HTTP_200_OK)

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {
                "salesforce_config": {
                    "my_domain_url": "string",
                    "consumer_key": "string",
                    "consumer_secret": "string",
                }
            },
            required=["salesforce_config"],
        ),
        responses={200: AutoSchemaHelper.schema_factory({"status": "string"})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def salesforce_connection(self, request):
        """
        Tests connecting to Salesforce with OAuth 2.0 Client Credentials that may not be saved yet: the My Domain URL,
        consumer key, and consumer secret of the organization's External Client App. A blank `consumer_secret` tests
        the stored secret, which requires the stored My Domain URL and consumer key. Errors return
        `{"status": "error", "message": "<message>"}` with HTTP 400.
        """
        org_id = self.get_organization(request)

        data = request.data.get("salesforce_config", None) if isinstance(request.data, dict) else None
        if not isinstance(data, dict):
            return JsonResponse({"status": "error", "message": "malformed request"}, status=status.HTTP_400_BAD_REQUEST)

        # assume salesforce is enabled if you can get to this view
        params, message = _connection_params(data, org_id)
        if params is not None:
            connected, message, _sf = check_salesforce_connection(params)
            if connected:
                return JsonResponse({"status": "success"})
        return JsonResponse({"status": "error", "message": message}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        request=None,
        responses={200: AutoSchemaHelper.schema_factory({"success": "boolean", "status": "string", "message": "string"})},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def sync(self, request):
        """
        Sync all eligible PropertyViews with Salesforce Benchmark objects.
        Use the saved 'last_update_date' and the configured indication label to determine eligibility
        """
        org_id = self.get_organization(request)
        the_status, messages = auto_sync_salesforce_properties(org_id)

        if the_status:
            return JsonResponse({"success": True, "status": "success", "message": "successfully updated Salesforce"})
        else:
            return JsonResponse({"status": "error", "message": messages}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        parameters=[AutoSchemaHelper.path_id_field("Salesforce config ID")],
        responses={200: SalesforceConfigResponseSerializer},
    )
    @method_decorator(
        [
            require_organization_id,
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    def retrieve(self, request, pk=0):
        organization = self.get_organization(request)
        if pk == 0:
            try:
                return JsonResponse(
                    {
                        "status": "success",
                        "salesforce_config": SalesforceConfigSerializer(
                            SalesforceConfig.objects.filter(organization=organization).first()
                        ).data,
                    },
                    status=status.HTTP_200_OK,
                )
            except Exception:
                return JsonResponse(
                    {"status": "error", "message": "No configs exist with this identifier"}, status=status.HTTP_404_NOT_FOUND
                )
        else:
            try:
                data = SalesforceConfigSerializer(SalesforceConfig.objects.get(id=pk, organization=organization)).data
                return JsonResponse({"status": "success", "salesforce_config": data}, status=status.HTTP_200_OK)
            except SalesforceConfig.DoesNotExist:
                return JsonResponse(
                    {"status": "error", "message": f"SalesforceConfig with id {pk} does not exist"}, status=status.HTTP_404_NOT_FOUND
                )

    @extend_schema(
        parameters=[AutoSchemaHelper.path_id_field("Salesforce config ID")],
        responses={200: AutoSchemaHelper.schema_factory({"status": "string", "message": "string"})},
    )
    @method_decorator(
        [
            require_organization_id,
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    def destroy(self, request, pk):
        organization_id = self.get_organization(request)

        try:
            SalesforceConfig.objects.get(id=pk, organization=organization_id).delete()
        except SalesforceConfig.DoesNotExist:
            return JsonResponse(
                {"status": "error", "message": f"SalesforceConfig with id {pk} does not exist"}, status=status.HTTP_404_NOT_FOUND
            )

        return JsonResponse({"status": "success", "message": f"Successfully deleted SalesforceConfig ID {pk}"}, status=status.HTTP_200_OK)

    @extend_schema(
        parameters=[timezone_param],
        request=SALESFORCE_CONFIG_BODY,
        responses={200: SalesforceConfigResponseSerializer},
    )
    @method_decorator(
        [
            require_organization_id,
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    def create(self, request):
        org_id = int(self.get_organization(request))
        try:
            Organization.objects.get(pk=org_id)
        except Organization.DoesNotExist:
            return JsonResponse({"status": "error", "message": "bad organization_id"}, status=status.HTTP_400_BAD_REQUEST)

        data = deepcopy(request.data)
        data.update({"organization_id": org_id})

        error, msgs = _validate_data(data, org_id)
        if error is True:
            return JsonResponse({"status": "error", "message": ",".join(msgs)}, status=status.HTTP_400_BAD_REQUEST)
        serializer = SalesforceConfigSerializer(data=data)

        if not serializer.is_valid():
            error_response = {"status": "error", "message": "Data Validation Error", "errors": serializer.errors}
            return JsonResponse(error_response, status=status.HTTP_400_BAD_REQUEST)

        try:
            serializer.save()

            # setup Salesforce update scheduled tasks
            data["timezone"] = request.GET.get("timezone", None)
            schedule_sync(data, org_id)

            return JsonResponse({"status": "success", "salesforce_config": serializer.data}, status=status.HTTP_200_OK)
        except IntegrityError:
            return JsonResponse(
                {"status": "error", "message": "Only one Salesforce config can be created per organization"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except django.core.exceptions.ValidationError as e:
            message_dict = e.message_dict
            return JsonResponse({"status": "error", "message": "Bad Request", "errors": message_dict}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        parameters=[AutoSchemaHelper.path_id_field("Salesforce config ID"), timezone_param],
        request=SALESFORCE_CONFIG_BODY,
        responses={200: SalesforceConfigResponseSerializer},
    )
    @method_decorator(
        [
            require_organization_id,
            api_endpoint,
            ajax_request,
            has_perm("requires_owner"),
        ]
    )
    def update(self, request, pk):
        org_id = self.get_organization(request)

        salesforce_config = None
        try:
            salesforce_config = SalesforceConfig.objects.get(id=pk, organization=org_id)
        except SalesforceConfig.DoesNotExist:
            return JsonResponse(
                {"status": "error", "message": f"SalesforceConfig with id {pk} does not exist"}, status=status.HTTP_404_NOT_FOUND
            )

        data = deepcopy(request.data)
        data.update({"organization_id": org_id})
        error, msgs = _validate_data(data, org_id)
        if error is True:
            return JsonResponse({"status": "error", "message": ",".join(msgs)}, status=status.HTTP_400_BAD_REQUEST)

        serializer = SalesforceConfigSerializer(salesforce_config, data=data, partial=True)

        if not serializer.is_valid():
            return JsonResponse(
                {"status": "error", "message": "Bad Request", "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST
            )

        # setup Salesforce update scheduled tasks (if change detected); an omitted time is unchanged
        data.setdefault("update_at_hour", salesforce_config.update_at_hour)
        data.setdefault("update_at_minute", salesforce_config.update_at_minute)
        if data["update_at_hour"] != salesforce_config.update_at_hour or data["update_at_minute"] != salesforce_config.update_at_minute:
            data["timezone"] = request.GET.get("timezone", None)
            schedule_sync(data, org_id)

        try:
            serializer.save()

            return JsonResponse(
                {
                    "status": "success",
                    "salesforce_config": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except django.core.exceptions.ValidationError as e:
            message_dict = e.message_dict
            # rename key __all__ to general to make it more user-friendly
            if "__all__" in message_dict:
                message_dict["general"] = message_dict.pop("__all__")

            return JsonResponse(
                {
                    "status": "error",
                    "message": "Bad request",
                    "errors": message_dict,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Bad request",
                    "errors": str(e),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
