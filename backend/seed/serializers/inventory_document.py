"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:author Katherine Fleming <katherine.fleming@nlr.gov>
"""

from rest_framework import serializers

from seed.models import InventoryDocument
from seed.serializers.base import ChoiceField


class InventoryDocumentSerializer(serializers.ModelSerializer):
    file_type = ChoiceField(choices=InventoryDocument.FILE_TYPES)
    category = ChoiceField(choices=InventoryDocument.CATEGORIES, required=False)

    class Meta:
        model = InventoryDocument
        # Not the SEED Agent's bookkeeping, which has its own endpoint (/api/v4/agent/.../documents/)
        exclude = ("indexed_at", "index_requested_at", "index_error")
