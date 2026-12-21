"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:author Nicholas Long <nicholas.long@nlr.gov>
"""

from rest_framework import serializers

from seed.models import BuildingFile
from seed.serializers.base import ChoiceField


class BuildingFileSerializer(serializers.ModelSerializer):
    file_type = ChoiceField(choices=BuildingFile.BUILDING_FILE_TYPES)
    organization_id = serializers.IntegerField(allow_null=True, read_only=True)

    class Meta:
        model = BuildingFile
        # Not the SEED Agent's bookkeeping, which has its own endpoint (/api/v4/agent/.../documents/)
        exclude = ("indexed_at", "index_requested_at", "index_error")
