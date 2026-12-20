"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Distribution events for the agents: where one property's site EUI sits among similar buildings, and where the buildings of an
inventory sit among the buildings of each of their property types, from the ENERGY STAR Data Explorer data (see `benchmarks`).
SEED reads the values and writes the sentences; the model has no part in either. A property or property type the data has no
distribution for is said so, and is never compared with another type.
"""

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from quantityfield.units import ureg

from seed.agent import benchmarks
from seed.agent.charts import shown, to_number
from seed.agent.columns import display_unit_label, number_expression, state_value, value_expression
from seed.models import PropertyView
from seed.serializers.pint import display_units

SITE_EUI = "site_eui"
PROPERTY_TYPE = "property_type"
GROSS_FLOOR_AREA = "gross_floor_area"
YEAR_BUILT = "year_built"
MAX_TYPES = 8  # the property types of an inventory that are drawn, the ones with the most buildings first
BINS = 24  # of the histogram of an inventory's buildings
EXAMPLE_TYPES = "Office, Retail Store, Supermarket/Grocery Store, College/University and Worship Facility"
NOT_COVERED = "The data has no K-12 schools, hotels, multifamily housing or hospitals, among others."


@dataclass(frozen=True)
class Fields:
    """The property columns a comparison reads, or None for one the organization does not have"""

    eui: dict | None
    kind: dict | None
    area: dict | None
    year: dict | None


def fields_of(columns: Sequence[dict]) -> Fields:
    """The standard (not extra data or related) columns of site EUI, property type, gross floor area and year built"""
    named = {
        column["column_name"]: column
        for column in columns
        if not column["related"] and not column["is_extra_data"] and not column["derived_column"]
    }
    return Fields(named.get(SITE_EUI), named.get(PROPERTY_TYPE), named.get(GROSS_FLOOR_AREA), named.get(YEAR_BUILT))


@dataclass(frozen=True)
class Units:
    """The organization's units of EUI and floor area against the data's (kBtu/ft²/year and ft²)"""

    label: str  # of the EUI
    per_data: float  # the EUI of the organization's units that is 1 kBtu/ft²/year
    sqft: float  # the ft² that are 1 of the organization's area unit


def units_of(organization, eui_column: dict) -> Units:
    eui = ureg.Quantity(1, "kBtu/ft**2/year")
    area = ureg.Quantity(1, "ft**2")
    return Units(
        label=display_unit_label(organization, eui_column) or benchmarks.UNIT,
        per_data=float(eui.to(display_units(organization, eui)).magnitude),
        sqft=1 / float(area.to(display_units(organization, area)).magnitude),
    )


def describe(match: benchmarks.Match) -> str:
    """The buildings a row is of, as in "Office buildings of 200,000 - 499,999 ft², built 1980-1999" """
    row = match.row
    text = f"{row.type} buildings"
    if row.size != benchmarks.ALL:
        text += f" of {row.size} ft²"
    if row.age != benchmarks.ALL:
        text += f"{',' if row.size != benchmarks.ALL else ''} built {row.age}"
    return text


def provenance(match: benchmarks.Match) -> str:
    row = match.row
    count = f"{row.sample} buildings in " if row.sample else ""
    return f"{count}{benchmarks.SOURCE}{f', {row.year}' if row.year else ''}"


def event_of(
    match: benchmarks.Match, units: Units, *, title: str, marker: dict | None, histogram: dict | None, buildings: dict | None
) -> dict:
    """A distribution event, in the organization's units: the curve of the row, and where a building, or the buildings, sit"""
    row = match.row
    curve = benchmarks.Curve(row.percentiles).points()
    return {
        "type": "distribution",
        "title": title,
        "metric": "Site EUI",
        "unit": units.label,
        "x": [benchmarks.rounded(value * units.per_data) for value, _ in curve],
        "density": [benchmarks.rounded(density / units.per_data) for _, density in curve],
        "percentiles": {
            str(percent): benchmarks.rounded(value * units.per_data)
            for percent, value in zip(benchmarks.PERCENTS, row.percentiles, strict=True)
        },
        "benchmark": {
            "type": row.type,
            "level": match.level,
            "size": row.size,
            "age": row.age,
            "sample": row.sample,
            "year": row.year,
            "source": benchmarks.SOURCE,
            "relaxed": list(match.relaxed),
            "compared_with": describe(match),
        },
        "marker": marker,
        "histogram": histogram,
        "buildings": buildings,
    }


def percent_text(percent: float) -> str:
    """The percent of buildings that use less than a building, as it reads in a sentence"""
    if percent < 1:
        return "less than 1%"
    if percent > 99:
        return "more than 99%"
    return f"about {round(percent)}%"


def relaxed_note(match: benchmarks.Match, kind: benchmarks.TypeMatch) -> list[str]:
    """What the comparison could not be made on, for the sentences that say what it is"""
    notes = []
    if match.level == "category" and kind.subtype:
        notes.append(f"{kind.subtype} has too few buildings in the data for its own distribution, so it is compared with its category")
    if "size" in match.relaxed:
        notes.append("there are too few buildings of this size, so every size is included")
    if "age" in match.relaxed:
        notes.append("there are too few buildings of this age, so every age is included")
    return notes


def compare_property(property_view: PropertyView, organization, columns: Sequence[dict]) -> tuple[dict | None, str]:
    """
    (a distribution event, the text that says what it shows) for one property, or (None, why there is none) when it has no
    site EUI or property type, or the data has no distribution for its type
    """
    fields = fields_of(columns)
    state = property_view.state
    if fields.eui is None or fields.kind is None:
        return None, "This organization has no site EUI or property type column to compare with similar buildings."
    value = to_number(state_value(state, fields.eui, organization))
    if value is None:
        return None, f"This property has no site EUI in {property_view.cycle.name}, so there is nothing to place among similar buildings."
    kind_text = state_value(state, fields.kind, organization)
    if not isinstance(kind_text, str) or not kind_text.strip():
        return None, f"This property has no property type in {property_view.cycle.name}, so SEED cannot tell which buildings are similar."
    kind = benchmarks.resolve_type(kind_text)
    if kind is None:
        return None, (
            f"The {benchmarks.SOURCE} data SEED holds has no distribution for the property type “{kind_text.strip()}”, and SEED "
            f"does not compare a building with another type. It has types such as {EXAMPLE_TYPES}. {NOT_COVERED}"
        )

    units = units_of(organization, fields.eui)
    area = to_number(state_value(state, fields.area, organization)) if fields.area else None
    year = to_number(state_value(state, fields.year, organization)) if fields.year else None
    match = benchmarks.find_row(
        kind,
        benchmarks.size_band(area * units.sqft if area is not None else None),
        benchmarks.age_band(year),
    )
    if match is None:
        return None, f"The {benchmarks.SOURCE} data has too few {kind_text.strip()} buildings to compare this property with."

    curve = benchmarks.Curve(match.row.percentiles)
    percent = curve.percentile_of(value / units.per_data)
    marker = {"name": "This property", "value": benchmarks.rounded(value), "percentile": round(percent, 1)}
    event = event_of(match, units, title=match.row.type, marker=marker, histogram=None, buildings=None)

    low, median, high = (shown(event["percentiles"][key]) for key in ("25", "50", "75"))
    side = "higher" if percent >= 50 else "lower"
    text = (
        f"This property's site EUI is {shown(value)} {units.label}, {side} than {percent_text(percent if percent >= 50 else 100 - percent)} "
        f"of {describe(match)} ({provenance(match)}). Their median is {median} and the middle half of them are from {low} to {high}."
    )
    notes = relaxed_note(match, kind)
    text += f" Note that {'; '.join(notes)}." if notes else ""
    text += " Climate zone and weekly hours are not used: every climate zone and every number of weekly hours is included."
    return event, text


@dataclass
class Group:
    """The buildings of an inventory that are compared with the same row of the data"""

    match: benchmarks.Match
    values: list[float]  # site EUI in the data's unit


def histogram_of(values: Sequence[float], top: float, units: Units) -> dict:
    """The values in equal bins from 0 to `top`, as a density (so that it is drawn against the curve), and how many are above"""
    width = top / BINS
    counts = [0] * BINS
    above = 0
    for value in values:
        if value > top:
            above += 1
        else:
            counts[min(int(max(value, 0) / width), BINS - 1)] += 1
    scale = len(values) * width
    return {
        "edges": [benchmarks.rounded(width * index * units.per_data) for index in range(BINS + 1)],
        "density": [benchmarks.rounded(count / scale / units.per_data) for count in counts],
        "above": above,
    }


def compare_portfolio(views, organization, columns: Sequence[dict]) -> tuple[list[dict], str]:
    """
    (a distribution event for each property type of the buildings that has a distribution in the data, the text that says where the
    buildings are), or ([], why there is none)
    """
    fields = fields_of(columns)
    if fields.eui is None or fields.kind is None:
        return [], "This organization has no site EUI or property type column to compare with."
    units = units_of(organization, fields.eui)

    rows = views.order_by().annotate(kind=value_expression(organization, fields.kind), eui=number_expression(organization, fields.eui))
    groups: dict[tuple[str, str], Group] = {}
    resolved: dict[str, benchmarks.Match | None] = {}
    without_eui = without_type = 0
    uncovered: Counter[str] = Counter()
    for kind_text, eui in rows.values_list("kind", "eui").iterator(chunk_size=5000):
        value = to_number(eui)
        text = str(kind_text).strip() if kind_text is not None else ""
        if not text:
            without_type += 1
            continue
        if value is None:
            without_eui += 1
            continue
        if text not in resolved:
            kind = benchmarks.resolve_type(text)
            resolved[text] = benchmarks.find_row(kind) if kind else None
        match = resolved[text]
        if match is None:
            uncovered[text] += 1
            continue
        group = groups.setdefault((match.level, match.row.type), Group(match, []))
        group.values.append(value / units.per_data)

    ordered = sorted(groups.values(), key=lambda group: (-len(group.values), group.match.row.type))
    events: list[dict] = []
    lines: list[str] = []
    for group in ordered[:MAX_TYPES]:
        values = sorted(group.values)
        curve = benchmarks.Curve(group.match.row.percentiles)
        top = max(curve.points()[-1][0], values[int(0.95 * (len(values) - 1))])
        median_of_buildings = statistics.median(values)
        benchmark_median = group.match.row.percentiles[2]
        above = sum(1 for value in values if value > benchmark_median)
        buildings = {
            "count": len(values),
            "median": benchmarks.rounded(median_of_buildings * units.per_data),
            "above_median": benchmarks.rounded(above / len(values)),
        }
        events.append(
            event_of(
                group.match, units, title=group.match.row.type, marker=None, histogram=histogram_of(values, top, units), buildings=buildings
            )
        )
        count = f"{len(values):,} building{'s' if len(values) != 1 else ''}"
        lines.append(
            f"- **{group.match.row.type}** ({count}): their median site EUI is {shown(buildings['median'])} {units.label}, against "
            f"{shown(events[-1]['percentiles']['50'])} for {describe(group.match)}; {above / len(values):.0%} use more than that median."
        )
    if not events:
        reason = "None of the buildings can be placed among the benchmark distributions."
        return [], f"{reason} {_not_compared(without_eui, without_type, uncovered)}".strip()

    compared = sum(len(group.values) for group in ordered)
    head = (
        f"Here is where {compared:,} building{'s' if compared != 1 else ''} sit among the buildings of their property type in the "
        f"{benchmarks.SOURCE} data (site EUI, every size, age and climate zone of each type). The curve is the data's distribution and "
        "the bars are your buildings."
    )
    more = len(ordered) - MAX_TYPES
    tail = [f"{more} more property type{'s' if more != 1 else ''} are not drawn."] if more > 0 else []
    return events, "\n\n".join(
        [head, "\n".join(lines), " ".join([*tail, _not_compared(without_eui, without_type, uncovered)]).strip()]
    ).strip()


def _not_compared(without_eui: int, without_type: int, uncovered: Counter[str]) -> str:
    """The buildings left out, and why"""
    parts = []
    if uncovered:
        named = ", ".join(f"{name} ({count:,})" for name, count in uncovered.most_common(4))
        more = "…" if len(uncovered) > 4 else ""
        parts.append(f"{sum(uncovered.values()):,} buildings are of types the data has no distribution for: {named}{more}")
    if without_eui:
        parts.append(f"{without_eui:,} have no site EUI")
    if without_type:
        parts.append(f"{without_type:,} have no property type")
    return f"Not compared: {'; '.join(parts)}." if parts else ""
