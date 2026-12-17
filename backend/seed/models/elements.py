"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging

from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Upper
from django_extensions.db.models import TimeStampedModel

from seed.models import Organization, Property, Uniformat

logger = logging.getLogger(__name__)


class ElementQuerySet(models.QuerySet):
    def most_urgent(self):
        """Least remaining service life first, then the oldest installation; elements without them last"""
        return self.order_by(
            models.F("remaining_service_life").asc(nulls_last=True), models.F("installation_date").asc(nulls_last=True), "id"
        )


class Element(TimeStampedModel):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, db_index=True)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="elements", db_index=True)
    code = models.ForeignKey(Uniformat, on_delete=models.PROTECT, related_name="elements", db_index=True)
    element_id = models.CharField(max_length=36, null=True, db_index=True)
    description = models.TextField(null=True, db_collation="natural_sort")
    installation_date = models.DateField(null=True, db_index=True)
    condition_index = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(100.0)], null=True)
    remaining_service_life = models.FloatField(null=True)
    replacement_cost = models.FloatField(validators=[MinValueValidator(0.0)], null=True)
    manufacturing_date = models.DateField(null=True)
    extra_data = models.JSONField(default=dict)

    objects = ElementQuerySet.as_manager()

    # Potential future fields
    # - installation cost
    # - operation & maintenance cost
    # - annualized_lifecycle

    class Meta:
        indexes = [
            GinIndex(fields=["extra_data"], name="extra_data_gin_idx"),
            # for the SEED Agent's "which buildings mention" search, a case-insensitive substring match (icontains)
            GinIndex(OpClass(Upper("description"), name="gin_trgm_ops"), name="element_description_trgm"),
        ]
        ordering = ["-installation_date", "description"]
        unique_together = ["organization", "element_id"]
