"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from rest_framework import serializers

from seed.models.salesforce_configs import SalesforceConfig, is_valid_salesforce_domain
from seed.serializers.base import EncryptedSecretField


class SalesforceConfigSerializer(serializers.ModelSerializer):
    organization_id = serializers.IntegerField(required=True)
    password = EncryptedSecretField(required=False, allow_blank=True, allow_null=True)
    security_token = EncryptedSecretField(required=False, allow_blank=True, allow_null=True, trim_whitespace=True)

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
            "url",
            "username",
            "password",
            "security_token",
            "domain",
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

    def validate_domain(self, value):
        if value and not is_valid_salesforce_domain(value):
            raise serializers.ValidationError("Invalid Salesforce domain")
        return value
