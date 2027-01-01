"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What SEED itself knows about how one property uses energy, as numbered sources for the agent: its meter readings, summed by fuel
and month, and the results of the latest BETTER analysis of it (a change-point model of its own meter data, with the measures
and savings it found). They come before the documents and the reference library, as they are about this building.
"""

import calendar
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from dateutil.relativedelta import relativedelta
from django.utils import timezone

from seed.agent.retrieval import Passage
from seed.analysis_pipelines.utils import get_json_path
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import Analysis, AnalysisPropertyView, Meter, MeterReading, Property, PropertyView

METERS_TITLE = "Meter readings in SEED"
BETTER_TITLE = "BETTER analysis"
RECENT_MONTHS = 12
EARLIER_YEARS = 3
# Of a month's time, what each fuel must have readings for, for the month to count as whole
WHOLE_MONTH = 0.9
WINTER = (12, 1, 2)
SUMMER = (6, 7, 8)
LATE_MONTHS = 3  # how many of the latest months may be left out for readings that have not all come in yet

# What BETTER's results say, where, and in which unit (as the BETTER pipeline stores them, see analysis_pipelines.better)
BETTER_FIGURES: tuple[tuple[str, str, str, float], ...] = (
    ("Potential energy savings", "assessment.assessment_results.assessment_energy_use.energy_savings_combined", "kWh", 1),
    ("Potential electricity savings", "assessment.assessment_results.assessment_energy_use.energy_savings_e", "kWh", 1),
    ("Potential fuel savings", "assessment.assessment_results.assessment_energy_use.energy_savings_f", "kWh", 1),
    ("Potential cost savings", "assessment.assessment_results.assessment_energy_use.cost_savings_combined", "USD", 1),
    ("Potential electricity cost savings", "assessment.assessment_results.assessment_energy_use.cost_savings_e", "USD", 1),
    ("Potential fuel cost savings", "assessment.assessment_results.assessment_energy_use.cost_savings_f", "USD", 1),
    ("Potential GHG emissions reduction", "assessment.assessment_results.assessment_energy_use.ghg_reductions_combined", "MtCO2e", 0.001),
)
VALID_ELECTRICITY = "assessment.assessment_results.assessment_energy_use.valid_model_e"
VALID_FUEL = "assessment.assessment_results.assessment_energy_use.valid_model_f"
R2_ELECTRICITY = "inverse_model.ELECTRICITY.r2"
R2_FUEL = "inverse_model.FOSSIL_FUEL.r2"


@dataclass(frozen=True)
class MonthlyEnergy:
    """
    A property's metered energy use (kBtu) by calendar month and fuel, and how much of each month the readings cover. A fuel
    without readings in a month is not in its `usage`: how much was used is not known, which is not the same as none.
    """

    usage: dict[date, dict[str, float]]
    # Of each month's time, the share that each fuel's best covered meter has readings for (0 to 1)
    # shortcut: a gap in one of a fuel's several meters does not show, compare each meter once a replaced one can be told from a gap
    fuel_coverage: dict[date, dict[str, float]]

    def is_whole(self, month: date, fuels: Iterable[str]) -> bool:
        """Whether each of the fuels has readings for (nearly) all of the month"""
        coverage = self.fuel_coverage[month]
        return all(coverage.get(fuel, 0.0) >= WHOLE_MONTH for fuel in fuels)


def monthly_energy(prprty: Property) -> MonthlyEnergy | None:
    """The property's energy meter readings, shared among the calendar months they cover, or None if it has none"""
    types = dict(Meter.objects.filter(property=prprty).values_list("id", "type"))
    if not types:
        return None
    # Electricity that is relabeled, e.g., from unknown to grid, is one fuel
    if len(set(types.values()).intersection(Meter.GRID_ELECTRICITY_TYPES)) > 1:
        types = {pk: Meter.ELECTRICITY_GRID if kind in Meter.GRID_ELECTRICITY_TYPES else kind for pk, kind in types.items()}
    rows = MeterReading.objects.filter(meter__property=prprty).energy_use().monthly_usage(timezone.get_current_timezone())
    usage: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    fuel_coverage: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for meter_id, _, month, total, seconds in rows:
        fuel = Meter.ENERGY_TYPE_BY_METER_TYPE.get(types.get(meter_id), "Other")
        usage[month][fuel] += total or 0.0
        days = calendar.monthrange(month.year, month.month)[1]
        share = (seconds or 0.0) / (days * 86400)
        fuel_coverage[month][fuel] = max(fuel_coverage[month][fuel], share)
    if not usage:
        return None
    return MonthlyEnergy(usage=usage, fuel_coverage=fuel_coverage)


def building_evidence(property_view: PropertyView, access_level_instance: AccessLevelInstance | None = None) -> list[Passage]:
    """The property's meter readings and its latest BETTER analysis that the user may see, as passages, for those it has"""
    passages = (meter_passage(property_view), better_passage(property_view, access_level_instance))
    return [passage for passage in passages if passage is not None]


def _number(value: float) -> str:
    return f"{value:,.0f}"


def _month_name(first: date) -> str:
    return first.strftime("%b %Y")


def meter_passage(property_view: PropertyView) -> Passage | None:
    """
    The property's metered energy use in kBtu: by fuel for its latest 12 months of readings, month by month, with the share of
    each fuel, the winter and summer months, and the metered site EUI; and the totals of the calendar years before
    """
    prprty = property_view.property
    energy = monthly_energy(prprty)
    if energy is None:
        return None
    usage = energy.usage

    months = sorted(usage)
    # A year of calendar months, so months from before a gap are not taken for part of it, up to the latest with readings; or
    # to one shortly before that has them for every fuel, as the latest bills of each fuel do not come in together
    known = {fuel for month in months if month > months[-1] - relativedelta(months=RECENT_MONTHS) for fuel in usage[month]}
    late = [month for month in months if month >= months[-1] - relativedelta(months=LATE_MONTHS)]
    last = next((month for month in reversed(late) if energy.is_whole(month, known)), months[-1])
    recent = [month for month in months if last - relativedelta(months=RECENT_MONTHS) < month <= last]
    fuels = sorted({fuel for month in recent for fuel in usage[month]})
    before = [month for month in months if last - relativedelta(months=2 * RECENT_MONTHS) < month < recent[0]]
    # Whether a fuel is no longer used or its readings are missing is not known
    stopped = sorted(
        fuel for fuel in {fuel for month in before for fuel in usage[month]} if not any(energy.is_whole(month, [fuel]) for month in recent)
    )
    totals = {fuel: sum(usage[month].get(fuel, 0.0) for month in recent) for fuel in fuels}
    total = sum(totals.values())
    partial = [month for month in recent if not energy.is_whole(month, fuels)]

    def used(fuel: str, in_months: list[date]) -> str:
        """The fuel's use in the months, or "-" when it has readings in none of them"""
        values = [usage[month][fuel] for month in in_months if fuel in usage[month]]
        return _number(sum(values)) if values else "-"

    lines = [
        (
            f"Metered energy use of this building in SEED, in kBtu, summed by calendar month ({len(recent)} months of readings, "
            f"{_month_name(recent[0])} to {_month_name(recent[-1])})."
        ),
        "Totals by fuel: "
        + "; ".join(
            f"{fuel}: {_number(value)} kBtu ({value / total:.0%})" if total else f"{fuel}: {_number(value)} kBtu"
            for fuel, value in totals.items()
        )
        + f"; all fuels: {_number(total)} kBtu.",
    ]
    for fuel in fuels:
        whole = sum(energy.is_whole(month, [fuel]) for month in recent)
        if whole < len(recent):
            lines.append(
                f"{fuel} has complete readings for only {whole} of these {len(recent)} months, so its totals and those of all fuels leave "
                "out what it used in the others: they are too low, and give no site EUI for these months."
            )
    for fuel in stopped:
        if fuel not in fuels:
            lines.append(
                f"{fuel} had readings in the year before but has none in these {len(recent)} months: it is either no longer used, or its "
                "readings are missing and the totals are too low, so no site EUI is given."
            )
    if last < months[-1]:
        lines.append(f"Readings after {_month_name(last)} are left out, as they are not complete for every fuel.")
    area = _square_feet(property_view.state.gross_floor_area)
    if area and len(recent) == RECENT_MONTHS and not partial and not stopped:
        lines.append(f"Metered site EUI over these 12 months: {total / area:,.1f} kBtu/ft²/year (gross floor area {_number(area)} ft²).")
    for name, season_months in (("Winter (Dec to Feb)", WINTER), ("Summer (Jun to Aug)", SUMMER)):
        season = [month for month in recent if month.month in season_months]
        if season:
            by_fuel = ", ".join(f"{fuel} {used(fuel, season)}" for fuel in fuels)
            lines.append(f"{name} months, kBtu: {by_fuel}.")
    lines.append("Month | " + " | ".join(fuels) + ' | All fuels ("-" means no readings, not zero use)')
    for month in recent:
        flag = " (incomplete readings)" if month in partial else ""
        values = " | ".join(used(fuel, [month]) for fuel in fuels)
        lines.append(f"{_month_name(month)}{flag} | {values} | {_number(sum(usage[month].values()))}")

    earlier = sorted({month.year for month in months if month < recent[0]}, reverse=True)[:EARLIER_YEARS]
    if earlier:
        years = []
        for year in earlier:
            in_year = [month for month in months if month.year == year]
            in_use = sorted({fuel for month in in_year for fuel in usage[month]})
            short = [fuel for fuel in in_use if not all(energy.is_whole(month, [fuel]) for month in in_year)]
            absent = sorted({fuel for month in months if month.year < year for fuel in usage[month]}.difference(in_use))
            years.append(
                f"{year}: {_number(sum(sum(usage[month].values()) for month in in_year))} kBtu over {len(in_year)} months"
                + (f" (too low: some months lack readings of {', '.join(short)})" if short else "")
                + (
                    f" (no readings of {', '.join(absent)}, which has them in an earlier year: no longer used, or too low)"
                    if absent
                    else ""
                )
            )
        lines.append("Earlier calendar years, all fuels: " + "; ".join(years) + ".")
    return Passage(owner_id=prprty.pk, title=METERS_TITLE, page=None, text="\n".join(lines), kind="meters")


def _square_feet(area: Any) -> float | None:
    if area is None:
        return None
    try:
        value = area.to("ft**2").magnitude if hasattr(area, "to") else float(area)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _measure_names(measures: Any) -> list[str]:
    """The measures BETTER recommends: a list of tokens since BETTER 1.7, a token to true or false before"""
    tokens: Iterable = measures if isinstance(measures, list) else [token for token, applies in (measures or {}).items() if applies]
    return [str(token).replace("_", " ").capitalize() for token in tokens if token and str(token) != "OTHER_AREAS"]


def better_passage(property_view: PropertyView, access_level_instance: AccessLevelInstance | None = None) -> Passage | None:
    """
    The results of the latest completed BETTER analysis of the property: the measures it recommends, their savings, its models.
    As on the property's page, only an analysis within the user's access level instance is used, and not, e.g., an ancestor's
    portfolio analysis that includes the property. Without one, only what everyone who may see the property may see is.
    """
    within = access_level_instance or property_view.property.access_level_instance
    found = (
        AnalysisPropertyView.objects.filter(
            property=property_view.property,
            analysis__service=Analysis.BETTER,
            analysis__status=Analysis.COMPLETED,
            analysis__organization_id=within.organization_id,
            analysis__access_level_instance__lft__gte=within.lft,
            analysis__access_level_instance__rgt__lte=within.rgt,
        )
        .exclude(parsed_results={})
        .select_related("analysis", "cycle")
        .order_by("-analysis__end_time", "-analysis_id")
        .first()
    )
    if found is None:
        return None

    results = found.parsed_results
    analysis = found.analysis
    finished = analysis.end_time.date().isoformat() if analysis.end_time else "date unknown"
    lines = [
        (
            f'BETTER (Building Efficiency Targeting Tool for Energy Retrofits, LBNL) analysis "{analysis.name}" of this building\'s own meter '
            f"data, for the {found.cycle.name} cycle, completed {finished}. Its findings are specific to this building."
        )
    ]
    measures = _measure_names(get_json_path("assessment.ee_measures", results))
    lines.append("Measures BETTER recommends: " + ("; ".join(measures) if measures else "none") + ".")
    valid = {"electricity": get_json_path(VALID_ELECTRICITY, results), "fuel": get_json_path(VALID_FUEL, results)}
    for label, path, unit, multiplier in BETTER_FIGURES:
        value = get_json_path(path, results)
        # BETTER's savings for a fuel whose model is not valid mean nothing
        fuel = "electricity" if "electricity" in label else "fuel" if "fuel" in label else None
        if value in (None, "") or (fuel and not valid[fuel]):
            continue
        try:
            lines.append(f"{label}: {float(value) * multiplier:,.2f} {unit}.")
        except (TypeError, ValueError):
            continue
    for label, key, r2 in (("electricity", "electricity", R2_ELECTRICITY), ("fossil fuel", "fuel", R2_FUEL)):
        fit = get_json_path(r2, results)
        fit_text = f" (R² {float(fit):.2f})" if isinstance(fit, int | float) else ""
        if valid[key] is not None:
            lines.append(
                f"Change-point model of {label} use: {'valid' if valid[key] else 'not valid, so its savings are left out'}{fit_text}."
            )
    return Passage(owner_id=analysis.pk, title=f"{BETTER_TITLE}: {analysis.name}", page=None, text="\n".join(lines), kind="analysis")
