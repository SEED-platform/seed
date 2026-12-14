"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from seed.models.salesforce_configs import SalesforceConfig
from seed.serializers.base import WriteOnlySecretField
from seed.utils.encrypt import decrypt_secret
from seed.utils.salesforce_domain import MAX_MY_DOMAIN_URL_LENGTH, InvalidMyDomainURLError, normalize_my_domain_url

# The fields that the stored consumer secret is bound to (it is only ever sent to the stored My Domain, with its key)
SECRET_BOUND_FIELDS = ("my_domain_url", "consumer_key")


class SalesforceConfigSerializer(serializers.ModelSerializer):
    organization_id = serializers.IntegerField(required=True)
    my_domain_url = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=MAX_MY_DOMAIN_URL_LENGTH, help_text="Salesforce My Domain URL"
    )
    consumer_key = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=255, help_text="Consumer key of the External Client App"
    )
    consumer_secret = WriteOnlySecretField(
        trim_whitespace=True,
        help_text="Consumer secret of the External Client App. It is never returned; a blank or null value keeps the stored secret.",
    )
    consumer_secret_configured = serializers.SerializerMethodField()

    class Meta:
        model = SalesforceConfig
        fields = (
            "id",
            "organization_id",
            "indication_label",
            "violation_label",
            "compliance_label",
            "account_rec_type",
            "contact_rec_type",
            "last_update_date",
            "unique_benchmark_id_fieldname",
            "seed_benchmark_id_column",
            "my_domain_url",
            "consumer_key",
            "consumer_secret",
            "consumer_secret_configured",
            "cycle_fieldname",
            "status_fieldname",
            "labels_fieldname",
            "contact_email_column",
            "contact_name_column",
            "account_name_column",
            "default_contact_account_name",
            "data_admin_name_column",
            "data_admin_email_column",
            "data_admin_account_name_column",
            "data_admin_contact_fieldname",
            "default_data_admin_account_name",
            "logging_email",
            "benchmark_contact_fieldname",
            "update_at_hour",
            "update_at_minute",
            "delete_label_after_sync",
        )

    @extend_schema_field(serializers.BooleanField(help_text="Whether a consumer secret that can be decrypted is stored"))
    def get_consumer_secret_configured(self, obj) -> bool:
        context = f"organization {obj.organization_id} Salesforce consumer_secret"
        return bool(decrypt_secret(obj.consumer_secret, context=context))

    def validate_my_domain_url(self, value):
        if not value:
            return None
        try:
            return normalize_my_domain_url(value)
        except InvalidMyDomainURLError as e:
            raise serializers.ValidationError(str(e)) from None

    def validate_consumer_key(self, value):
        return value or None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = self.instance
        if not isinstance(instance, SalesforceConfig) or not instance.consumer_secret or "consumer_secret" in attrs:
            return attrs

        # The stored consumer secret is bound to the My Domain URL and consumer key it was entered with, so that it is
        # never sent anywhere else: changing either requires entering the secret again, and clearing either clears it
        changed = [field for field in SECRET_BOUND_FIELDS if field in attrs and attrs[field] != (getattr(instance, field) or None)]
        if any(attrs[field] for field in changed):
            raise serializers.ValidationError(
                {"consumer_secret": "Enter the consumer secret again to change the Salesforce My Domain URL or consumer key."}
            )
        if changed:
            attrs["consumer_secret"] = None
        return attrs
