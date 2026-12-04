"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from functools import cache
from typing import Any

from rest_framework import serializers

from seed.models import Uniformat


@cache
def get_code_lookup() -> dict[int, str]:
    """Map Uniformat ids to codes, built on first use (not at import) and cached for the life of the process"""
    return {obj["id"]: obj["code"] for obj in Uniformat.objects.values("id", "code")}


class UniformatSerializer(serializers.ModelSerializer):
    id = serializers.ModelField(model_field=Uniformat._meta.get_field("code"), help_text=Uniformat._meta.get_field("code").help_text)
    parent = serializers.SerializerMethodField(
        help_text="If applicable, the higher-level Uniformat category that the current category is a child of"
    )

    class Meta:
        model = Uniformat
        exclude = ["code"]

    def get_parent(self, uniformat) -> str | None:
        return get_code_lookup()[uniformat.parent_id] if uniformat.parent_id else None


class UniformatChildSerializer(UniformatSerializer):
    children = serializers.SerializerMethodField(help_text="Sub-categories of the specified Uniformat category")

    def get_children(self, uniformat) -> list[dict[str, Any]]:
        children = Uniformat.objects.filter(code__startswith=uniformat.code).exclude(code=uniformat.code).order_by("code")
        return UniformatSerializer(children, many=True).data
