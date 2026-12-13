"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Energy use per property computed from meter readings, for the questions an inventory column can't answer ("which buildings
use a lot of energy in the summer?", "...in July?"). Readings are always kBtu in SEED (see `MeterReading`).

What the numbers mean, since a question never says:

* Every energy meter of a property is added up (all fuels). Cost, water and weather meters are left out, and so is energy a
  meter sends away (exported, or returned to a service).
* A reading is shared among the calendar months it covers, in proportion to the time in each. Billing periods rarely match
  the calendar, and some readings cover a year.
* A building counts only if its readings cover at least half of each month asked about, so a building missing a month isn't
  mistaken for a low user.
* The months are those within the selected cycle (its first year if it is longer than a year, and the calendar year it
  begins in if it is shorter). When no building has readings for them, the closest other year with readings is used
  instead, and the answer says so.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db.models import DateTimeField, F, FloatField, QuerySet, Sum, Value
from django.db.models.functions import Cast, Extract, ExtractMonth, ExtractYear, Greatest, Least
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
# Energy that leaves a property is not use
EXPORTING_CONNECTIONS = (Meter.EXPORTED, Meter.RETURNING_TO_SERVICE)

# How much of a month a meter's readings must cover for the month to count as having data
MIN_MONTH_COVERAGE = 0.5
# How many other years are tried when the selected cycle has no readings for the months
MAX_OTHER_YEARS = 8
# Cycles are meant to be a year. A shorter one (days to months) is read as the calendar year it begins in, and a longer one
# (some end decades out) as its first year.
MIN_CYCLE_DAYS = 300
MAX_CYCLE_DAYS = 400

MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
MONTH_NUMBERS = {name.lower(): number for number, name in enumerate(MONTH_NAMES, 1)} | {
    name[:3].lower(): number for number, name in enumerate(MONTH_NAMES, 1)
}
# Meteorological seasons of the northern hemisphere
SEASONS = {"spring": (3, 4, 5), "summer": (6, 7, 8), "fall": (9, 10, 11), "winter": (12, 1, 2)}
# The field the model gives its own months to, for what the named seasons and the year don't cover
ENERGY_USE = "energy_use"


def month_span(months: Iterable[int]) -> str:
    """The months as text: "June-August" (a run may cross the year end), "July", or "January, July" when they are not one run"""
    present = set(months)
    if len(present) == 12:
        return "January-December"
    starts = [month for month in sorted(present) if (month - 2) % 12 + 1 not in present]
    if len(starts) != 1:
        return ", ".join(MONTH_NAMES[month - 1] for month in sorted(present))
    first, last = starts[0], (starts[0] + len(present) - 2) % 12 + 1
    return MONTH_NAMES[first - 1] if first == last else f"{MONTH_NAMES[first - 1]}-{MONTH_NAMES[last - 1]}"


@dataclass(frozen=True)
class Metric:
    name: str
    short: str
    label: str
    months: tuple[int, ...]
    unit: str = "kBtu"
    season: str = ""  # set when the metric is a named season

    @property
    def span(self) -> str:
        return month_span(self.months)


def season_metric(season: str) -> Metric:
    months = SEASONS[season]
    name = season.capitalize()
    return Metric(
        f"{season}_energy", f"{name} energy use", f"{name} energy use ({month_span(months)}, from meter readings)", months, season=season
    )


METRICS = {
    metric.name: metric
    for metric in (
        *(season_metric(season) for season in SEASONS),
        Metric("annual_energy", "Annual energy use", "Energy use over the whole cycle (from meter readings)", tuple(range(1, 13))),
    )
}


def months_metric(months: Iterable[int]) -> Metric:
    """The metric for these months: a named one when they are a season or the year, and a new one for any others"""
    chosen = tuple(sorted(set(months)))
    for metric in METRICS.values():
        if tuple(sorted(metric.months)) == chosen:
            return metric
    span = month_span(chosen)
    return Metric(
        f"{ENERGY_USE}_{'_'.join(map(str, chosen))}", f"Energy use in {span}", f"Energy use in {span} (from meter readings)", chosen
    )


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    label: str
    other_year: bool = False
    adjusted: str = ""  # how a cycle that isn't a year was read, e.g. "its first year"


@dataclass
class MetricData:
    period: Period
    values: dict[int, float]  # property id -> kBtu, for the buildings with readings in each of the months
    partial: int = 0  # buildings with readings, but not for each of the months


def cycle_bounds(cycle: Cycle) -> tuple[datetime, datetime]:
    """The cycle's first instant and the instant after its last day (its end date is inclusive)"""
    zone = timezone.get_current_timezone()
    return (
        datetime.combine(cycle.start, time.min, tzinfo=zone),
        datetime.combine(cycle.end + timedelta(days=1), time.min, tzinfo=zone),
    )


def cycle_window(cycle: Cycle) -> tuple[datetime, datetime, str]:
    """The year of readings to use for a cycle, with how the cycle was read if it isn't about a year long"""
    start, end = cycle_bounds(cycle)
    days = (end - start).days
    if days > MAX_CYCLE_DAYS:
        return start, shift_years(start, 1), "its first year"
    if days < MIN_CYCLE_DAYS:
        year = start.replace(month=1, day=1)
        return year, shift_years(year, 1), f"the calendar year it begins in, {start.year}"
    return start, end, ""


def shift_years(moment: datetime, years: int) -> datetime:
    try:
        return moment.replace(year=moment.year + years)
    except ValueError:  # February 29
        return moment.replace(year=moment.year + years, day=28)


def month_slots(metric: Metric, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The first instant of each of the metric's months that falls wholly within [start, end), and of the month after it"""
    zone = timezone.get_current_timezone()
    slots = []
    year, month = start.year, start.month
    while True:
        first = datetime(year, month, 1, tzinfo=zone)
        after = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=zone)
        if after > end:
            return slots
        if month in metric.months and first >= start:
            slots.append((first, after))
        year, month = after.year, after.month


def month_usage(properties: Collection[int] | QuerySet, first: datetime, after: datetime) -> list[tuple[int, int, float, float]]:
    """(property id, meter id, kBtu, seconds covered) for the month, with each reading counted for the share of it in the month"""
    shared = Least(F("end_time"), Value(after, output_field=DateTimeField())) - Greatest(
        F("start_time"), Value(first, output_field=DateTimeField())
    )
    seconds = Cast(Extract(shared, "epoch"), FloatField())
    length = Cast(Extract(F("end_time") - F("start_time"), "epoch"), FloatField())
    return list(
        MeterReading.objects.filter(
            meter__property_id__in=properties,
            meter__type__in=ENERGY_METER_TYPES,
            start_time__lt=after,
            end_time__gt=first,
        )
        .filter(end_time__gt=F("start_time"))
        .exclude(meter__connection_type__in=EXPORTING_CONNECTIONS)
        .values("meter__property_id", "meter_id")
        .annotate(total=Sum(F("reading") * seconds / length), covered=Sum(seconds))
        .values_list("meter__property_id", "meter_id", "total", "covered")
    )


def measure(metric: Metric, properties: Collection[int] | QuerySet, period: Period) -> MetricData:
    """kBtu per property over the metric's months within the period, for those with readings across each month"""
    slots = month_slots(metric, period.start, period.end)
    totals: dict[int, float] = defaultdict(float)
    covered: dict[int, list[float]] = defaultdict(lambda: [0.0] * len(slots))
    for index, (first, after) in enumerate(slots):
        month_seconds = (after - first).total_seconds()
        for property_id, _, total, seconds in month_usage(properties, first, after):
            totals[property_id] += total or 0.0
            # the best covered meter says whether the month has data (a property may have a meter for each fuel)
            covered[property_id][index] = max(covered[property_id][index], (seconds or 0.0) / month_seconds)
    complete = {property_id for property_id, shares in covered.items() if min(shares) >= MIN_MONTH_COVERAGE}
    return MetricData(period, {property_id: totals[property_id] for property_id in complete}, len(totals) - len(complete))


def other_periods(metric: Metric, properties: Collection[int] | QuerySet, start: datetime, end: datetime) -> Iterator[Period]:
    """The years with readings in the metric's months, closest to the cycle first (the earlier of two equally close)"""
    years = set(
        MeterReading.objects.filter(meter__property_id__in=properties, meter__type__in=ENERGY_METER_TYPES)
        .annotate(month=ExtractMonth("start_time"), year=ExtractYear("start_time"))
        .filter(month__in=metric.months)
        .values_list("year", flat=True)
        .distinct()
    )
    shifts = sorted({year - start.year for year in years} - {0}, key=lambda shift: (abs(shift), shift))
    for shift in shifts[:MAX_OTHER_YEARS]:
        first, after = shift_years(start, shift), shift_years(end, shift)
        slots = month_slots(metric, first, after)
        if slots:
            first_year, last_year = slots[0][0].year, slots[-1][0].year
            years_label = str(first_year) if first_year == last_year else f"{first_year}-{last_year}"
            yield Period(first, after, f"{metric.span} {years_label}", other_year=True)


def metric_data(metric: Metric, properties: Collection[int] | QuerySet, cycle: Cycle) -> MetricData | None:
    """The metric's values for the cycle, or if no building has readings for its months then for the closest year that has them"""
    start, end, adjusted = cycle_window(cycle)
    data = measure(metric, properties, Period(start, end, cycle.name, adjusted=adjusted))
    if data.values:
        return data
    for period in other_periods(metric, properties, start, end):
        data = measure(metric, properties, period)
        if data.values:
            return data
    return None
