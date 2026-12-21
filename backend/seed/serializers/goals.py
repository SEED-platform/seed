"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging

from django.core.exceptions import ValidationError
from rest_framework import serializers

from seed.models import CycleGoal, Goal
from seed.models.goals import is_salesforce_id
from seed.serializers.cycles import CycleSerializer

logger = logging.getLogger(__name__)


def validate_salesforce_id(value):
    # DRF doesn't run validators on nulls, which mean that no Salesforce record is linked
    if not is_salesforce_id(value):
        raise ValidationError("Must be a Salesforce record ID of 15 or 18 letters and digits.")


class GoalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Goal
        fields = "__all__"
        extra_kwargs = {
            "salesforce_partner_id": {"validators": [validate_salesforce_id]},
            "salesforce_goal_id": {"validators": [validate_salesforce_id]},
        }

    def to_representation(self, obj):
        result = super().to_representation(obj)
        level_index = obj.access_level_instance.depth - 1

        details = {
            "level_name_index": level_index,
            "level_name": obj.organization.access_level_names[level_index],
            "baseline_cycle_name": obj.baseline_cycle.name,
            "eui_column1_name": self.get_column_name(obj.eui_column1),
            "eui_column2_name": self.get_column_name(obj.eui_column2),
            "eui_column3_name": self.get_column_name(obj.eui_column3),
            "area_column_name": self.get_column_name(obj.area_column),
        }
        if obj.type == "transaction":
            details["transactions_column_name"] = self.get_column_name(obj.transactions_column)
        result.update(details)

        if obj.partner_note_approval_user is not None:
            user = obj.partner_note_approval_user.user
            if user.first_name or user.last_name:
                result["partner_note_approval_user_name"] = user.get_full_name()
            else:
                result["partner_note_approval_user_name"] = user.username

        return result

    def validate(self, data):
        # partial update allows a cycle or ali to be blank
        baseline_cycle = data.get("baseline_cycle") or self.instance.baseline_cycle
        organization = data.get("organization") or self.instance.organization
        ali = data.get("access_level_instance") or self.instance.access_level_instance

        # referenced columns and the approving user must be of the organization too
        references = [data.get(field) for field in ("eui_column1", "eui_column2", "eui_column3", "area_column", "transactions_column")]
        references.append(data.get("partner_note_approval_user"))
        if not all(
            [
                getattr(baseline_cycle, "organization", None) == organization,
                getattr(ali, "organization", None) == organization,
                *(reference.organization == organization for reference in references if reference is not None),
            ]
        ):
            raise ValidationError("Organization mismatch.")

        # non Null columns must be unique
        eui_columns = [data.get("eui_column1"), data.get("eui_column2"), data.get("eui_column3")]
        unique_columns = {column for column in eui_columns if column is not None}
        if len(unique_columns) < len([column for column in eui_columns if column is not None]):
            raise ValidationError("Columns must be unique.")

        # partner approval must always record the approving user
        approval = data.get("partner_note_approval", getattr(self.instance, "partner_note_approval", False))
        approval_user = data.get("partner_note_approval_user", getattr(self.instance, "partner_note_approval_user", None))
        if approval and approval_user is None:
            raise ValidationError({"partner_note_approval_user": "An approving user is required when partner_note_approval is True."})

        return data

    def get_column_name(self, column):
        if not column:
            return None
        elif column.display_name:
            return column.display_name
        else:
            return column.column_name


class CycleGoalSerializer(serializers.ModelSerializer):
    goal = serializers.IntegerField(source="goal.id", read_only=True)

    def validate_current_cycle(self, current_cycle):
        if self.instance is not None and current_cycle.organization_id != self.instance.goal.organization_id:
            raise ValidationError("Organization mismatch.")
        return current_cycle

    def to_representation(self, obj):
        result = super().to_representation(obj)
        result["current_cycle"] = CycleSerializer(obj.current_cycle).data

        return result

    class Meta:
        model = CycleGoal
        fields = "__all__"
        extra_kwargs = {"salesforce_annual_report_id": {"validators": [validate_salesforce_id]}}
