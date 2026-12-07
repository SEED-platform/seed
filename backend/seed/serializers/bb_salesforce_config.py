"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from rest_framework import serializers

from seed.models import BBSalesforceConfig
from seed.models.bb_salesforce_config import is_salesforce_api_url
from seed.serializers.base import EncryptedSecretField


class BBSalesforceConfigSerializer(serializers.ModelSerializer):
    client_secret = EncryptedSecretField(required=False, allow_blank=True, allow_null=True, trim_whitespace=True)

    class Meta:
        model = BBSalesforceConfig
        fields = (
            "organization",
            "salesforce_url",
            "client_id",
            "client_secret",
        )

    def validate_salesforce_url(self, value):
        if not value:
            return value
        if not is_salesforce_api_url(value):
            # The Angular app adds line breaks at commas and spaces after colons, so the message has neither
            raise serializers.ValidationError("The Salesforce URL must be an HTTPS address ending in .salesforce.com/services")
        # API paths are appended to it
        return value.rstrip("/")
