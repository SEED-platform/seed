"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Energy use per property from meter readings (kBtu), for questions a column can't answer ("which buildings use a lot in
summer?"). What the numbers mean (all fuels, readings shared by month, half of each month covered, which year) is in
docs/source/agent.rst.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime

from dateutil.relativedelta import relativedelta
from django.db.models import QuerySet
from django.utils import timezone

from seed.models import Cycle, Meter, MeterReading

# How much of a month a meter's readings must cover for the month to count as having data
MIN_MONTH_COVERAGE = 0.5
# How many other years are tried when the selected cycle has no readings for the months
MAX_OTHER_YEARS = 8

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
    whole_months: str = ""  # the months a cycle that doesn't begin and end on month starts was read as, e.g. "July 2023 to June 2024"


@dataclass
class MetricData:
    period: Period
    values: dict[int, float]  # property id -> kBtu, for the buildings with readings in each of the months
    partial: int = 0  # buildings with readings, but not for each of the months and fuels


def cycle_window(cycle: Cycle) -> tuple[datetime, datetime, str]:
    """The year of readings to use for a cycle, with how the cycle was read if it isn't about a year long"""
    start, end, read_as = cycle.year_window()
    how = {Cycle.FIRST_YEAR: "its first year", Cycle.CALENDAR_YEAR: f"the calendar year it begins in, {start.year}"}
    return start, end, how.get(read_as, "")


def nearest_month_start(moment: datetime) -> datetime:
    """The first instant of the calendar month that starts nearest to the moment (the earlier one when equally near)"""
    first = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    after = first + relativedelta(months=1)
    return first if moment - first <= after - moment else after


def whole_month_window(start: datetime, end: datetime) -> tuple[datetime, datetime, str]:
    """
    The window with each end moved to the nearest month start, as only whole months are measured: a year from July 15 would
    otherwise leave out both Julys. With how it was read, if that changes the months, or an empty string.
    """
    first, after = nearest_month_start(start), nearest_month_start(end)
    every_month = METRICS["annual_energy"]
    months = [slot[0] for slot in month_slots(every_month, first, after)]
    if months == [slot[0] for slot in month_slots(every_month, start, end)] or not months:
        return start, end, ""
    return first, after, f"{month_label(months[0])} to {month_label(months[-1])}"


def month_label(first: datetime) -> str:
    return f"{MONTH_NAMES[first.month - 1]} {first.year}"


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


def measure(metric: Metric, properties: Collection[int] | QuerySet, period: Period) -> MetricData:
    """
    kBtu per property over the metric's months within the period, for those with readings across each month of every fuel that
    they have readings of at any time in the period: a fuel whose readings stop is not known to be unused.
    """
    slots = month_slots(metric, period.start, period.end)
    index_of = {first.date(): index for index, (first, _) in enumerate(slots)}
    seconds_in = [(after - first).total_seconds() for first, after in slots]
    totals: dict[int, float] = defaultdict(float)
    # property id -> meter type -> of each month, the share its best covered meter has readings for
    covered: dict[int, dict[int, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0] * len(slots)))
    readings = MeterReading.objects.filter(meter__property_id__in=properties).energy_use()
    rows = readings.monthly_usage(timezone.get_current_timezone(), period.start, period.end, months=metric.months)
    type_of: dict[int, int] = {}
    for meter_id, property_id, meter_type in readings.metered_between(period.start, period.end):
        # Electricity that is relabeled, e.g., from unknown to grid, is one fuel
        fuel = Meter.ELECTRICITY_GRID if meter_type in Meter.GRID_ELECTRICITY_TYPES else meter_type
        type_of[meter_id] = fuel
        covered[property_id].setdefault(fuel, [0.0] * len(slots))  # expected, even without readings in the metric's months
    for meter_id, property_id, month, total, seconds in rows:
        index = index_of.get(month)
        if index is None:  # a month outside the slots, e.g., before the first whole one
            continue
        totals[property_id] += total or 0.0
        shares = covered[property_id][type_of[meter_id]]
        shares[index] = max(shares[index], (seconds or 0.0) / seconds_in[index])
    complete = {
        property_id
        for property_id in totals
        if min(share for shares in covered[property_id].values() for share in shares) >= MIN_MONTH_COVERAGE
    }
    return MetricData(period, {property_id: totals[property_id] for property_id in complete}, len(totals) - len(complete))


def other_periods(metric: Metric, properties: Collection[int] | QuerySet, start: datetime, end: datetime) -> Iterator[Period]:
    """The years with readings in the metric's months, closest to the cycle first (the earlier of two equally close)"""
    readings = MeterReading.objects.filter(meter__property_id__in=properties).energy_use()
    # A reading counts for each month it covers, not just the one it starts in (an annual bill covers the summer)
    covered = readings.covered_months(timezone.get_current_timezone(), months=metric.months)
    # How many years each covered month is from the window's, which the window shifts by to cover it
    offsets = {((month.year - start.year) * 12 + month.month - start.month) // 12 for month in covered}
    shifts = sorted(offsets - {0}, key=lambda shift: (abs(shift), shift))
    for shift in shifts[:MAX_OTHER_YEARS]:
        first, after = start + relativedelta(years=shift), end + relativedelta(years=shift)
        slots = month_slots(metric, first, after)
        if slots:
            first_year, last_year = slots[0][0].year, slots[-1][0].year
            years_label = str(first_year) if first_year == last_year else f"{first_year}-{last_year}"
            yield Period(first, after, f"{metric.span} {years_label}", other_year=True)


def metric_data(metric: Metric, properties: Collection[int] | QuerySet, cycle: Cycle) -> MetricData | None:
    """The metric's values for the cycle, or if no building has readings for its months then for the closest year that has them"""
    start, end, adjusted = cycle_window(cycle)
    start, end, whole_months = whole_month_window(start, end)
    data = measure(metric, properties, Period(start, end, cycle.name, adjusted=adjusted, whole_months=whole_months))
    if data.values:
        return data
    for period in other_periods(metric, properties, start, end):
        data = measure(metric, properties, period)
        if data.values:
            return data
    return None
