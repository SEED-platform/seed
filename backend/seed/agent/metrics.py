"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Energy use per property computed from meter readings, for the questions an inventory column can't answer ("which buildings
use a lot of energy in the summer?"). Readings are always kBtu in SEED (see `MeterReading`).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db.models import Sum
from django.db.models.functions import ExtractMonth
from django.utils import timezone

from seed.models import Cycle, Meter, MeterReading

# Meters that do not measure energy: cost, water, weather
NON_ENERGY_METER_TYPES = {
    Meter.COST,
    Meter.POTABLE_INDOOR,
    Meter.POTABLE_OUTDOOR,
    Meter.POTABLE_MIXED,
    Meter.HEATING_DEGREE_DAYS,
    Meter.COOLING_DEGREE_DAYS,
    Meter.AVERAGE_TEMPERATURE,
    Meter.CUSTOM_METER,
}
ENERGY_METER_TYPES = [meter_type for meter_type, _ in Meter.ENERGY_TYPES if meter_type not in NON_ENERGY_METER_TYPES]


@dataclass(frozen=True)
class Metric:
    name: str
    short: str
    label: str
    months: tuple[int, ...]
    unit: str = "kBtu"


METRICS = {
    metric.name: metric
    for metric in (
        Metric("summer_energy", "Summer energy use", "Summer energy use (June-August, from meter readings)", (6, 7, 8)),
        Metric("winter_energy", "Winter energy use", "Winter energy use (December-February, from meter readings)", (12, 1, 2)),
        Metric("annual_energy", "Annual energy use", "Energy use over the whole cycle (from meter readings)", tuple(range(1, 13))),
    )
}


def cycle_bounds(cycle: Cycle) -> tuple[datetime, datetime]:
    """The cycle's first instant and the instant after its last day (its end date is inclusive)"""
    zone = timezone.get_current_timezone()
    return (
        datetime.combine(cycle.start, time.min, tzinfo=zone),
        datetime.combine(cycle.end + timedelta(days=1), time.min, tzinfo=zone),
    )


def metric_values(metric: Metric, property_ids: Collection[int], cycle: Cycle) -> dict[int, float]:
    """Total kBtu per property (by id) over the metric's months within the cycle; properties without readings are left out"""
    start, end = cycle_bounds(cycle)
    totals = (
        MeterReading.objects.filter(
            meter__property_id__in=property_ids, meter__type__in=ENERGY_METER_TYPES, start_time__gte=start, start_time__lt=end
        )
        .annotate(month=ExtractMonth("start_time"))
        .filter(month__in=metric.months)
        .values("meter__property_id")
        .annotate(total=Sum("reading"))
        .values_list("meter__property_id", "total")
    )
    return {property_id: total for property_id, total in totals if total is not None}
