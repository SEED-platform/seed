"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging
import re

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver

from seed.models import AccessLevelInstance, Column, Cycle, Organization, OrganizationUser, Property

logger = logging.getLogger(__name__)

GOAL_TYPE_CHOICES = (
    ("standard", "standard"),
    ("transaction", "transaction"),
)

SALESFORCE_ID = re.compile(r"[0-9A-Za-z]{15}(?:[0-9A-Za-z]{3})?")


def is_salesforce_id(value):
    """Whether `value` is shaped like a Salesforce record ID: 15 letters and digits, or 18 with the checksum suffix

    Members can edit the Salesforce IDs of goals, cycle goals, and benchmarks, and they're put into Salesforce API paths
    and SOQL. Salesforce decodes "%2F" in a path before it resolves "..", so even a quoted ID like "..%2F..%2Flimits"
    would reach another resource; only letters and digits are safe.
    """
    return isinstance(value, str) and SALESFORCE_ID.fullmatch(value) is not None


class Goal(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    access_level_instance = models.ForeignKey(AccessLevelInstance, on_delete=models.CASCADE)
    salesforce_partner_id = models.CharField(max_length=255, null=True)
    salesforce_partner_name = models.CharField(max_length=255, null=True)
    salesforce_goal_id = models.CharField(max_length=255, null=True)
    salesforce_goal_name = models.CharField(max_length=255, null=True)

    baseline_cycle = models.ForeignKey(Cycle, on_delete=models.CASCADE, related_name="goal_baseline_cycles")
    eui_column1 = models.ForeignKey(Column, on_delete=models.CASCADE, related_name="goal_eui_column1s")
    # eui column 2 and 3 optional
    eui_column2 = models.ForeignKey(Column, on_delete=models.CASCADE, related_name="goal_eui_column2s", blank=True, null=True)
    eui_column3 = models.ForeignKey(Column, on_delete=models.CASCADE, related_name="goal_eui_column3s", blank=True, null=True)
    area_column = models.ForeignKey(Column, on_delete=models.CASCADE, related_name="goal_area_columns")
    target_percentage = models.IntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    commitment_sqft = models.IntegerField(blank=True, null=True, validators=[MinValueValidator(0)])
    name = models.CharField(max_length=255)
    type = models.CharField(max_length=255, choices=GOAL_TYPE_CHOICES, default="standard")
    transactions_column = models.ForeignKey(
        Column, on_delete=models.CASCADE, related_name="goal_transactions_columns", blank=True, null=True
    )
    partner_note = models.TextField(default="", null=True, blank=True)
    partner_note_approval = models.BooleanField(default=False)
    partner_note_approval_time = models.DateTimeField(null=True, blank=True)
    partner_note_approval_user = models.ForeignKey(OrganizationUser, on_delete=models.SET_NULL, null=True, blank=True)

    def properties(self):
        # nested set bounds overlap across organizations' access level trees
        properties = Property.objects.filter(
            organization_id=self.organization_id,
            access_level_instance__lft__gte=self.access_level_instance.lft,
            access_level_instance__rgt__lte=self.access_level_instance.rgt,
        ).distinct()

        return properties

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="unique_goal_name_per_organization"),
        ]

    def save(self, *args, **kwargs):
        if self.type == "standard":
            self.transactions_column = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Goal - {self.name}"

    def eui_columns(self):
        """Preferred column order"""
        eui_columns = [self.eui_column1, self.eui_column2, self.eui_column3]
        return [column for column in eui_columns if column]


@receiver(post_save, sender=Goal)
def post_save_goal(sender, instance, **kwargs):
    from seed.models import GoalNote

    # retrieve a flat set of all property ids associated with this goal
    goal_property_ids = set(instance.properties().values_list("id", flat=True))

    # retrieve a flat set of all property ids from the previous goal (through goal note which has not been created/updated yet)
    previous_property_ids = set(instance.goalnote_set.values_list("property_id", flat=True))

    # create, or update has added more properties to the cycle goal
    new_property_ids = goal_property_ids - previous_property_ids
    # update has removed properties from the cycle goal
    removed_property_ids = previous_property_ids - goal_property_ids

    if new_property_ids:
        new_goal_notes = [GoalNote(goal=instance, property_id=id) for id in new_property_ids]
        GoalNote.objects.bulk_create(new_goal_notes)

    if removed_property_ids:
        GoalNote.objects.filter(goal=instance, property_id__in=removed_property_ids).delete()


class CycleGoal(models.Model):
    goal = models.ForeignKey(Goal, on_delete=models.CASCADE, related_name="current_cycles")
    current_cycle = models.ForeignKey(Cycle, on_delete=models.CASCADE, related_name="goals")
    salesforce_annual_report_id = models.CharField(max_length=255, null=True)
    salesforce_annual_report_name = models.CharField(max_length=255, null=True)

    def properties(self):
        properties = Property.objects.filter(
            Q(views__cycle=self.goal.baseline_cycle) | Q(views__cycle=self.current_cycle),
            organization_id=self.goal.organization_id,
            access_level_instance__lft__gte=self.goal.access_level_instance.lft,
            access_level_instance__rgt__lte=self.goal.access_level_instance.rgt,
        ).distinct()

        return properties
