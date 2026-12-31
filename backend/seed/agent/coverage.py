"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What an inventory has enough of to be asked about, so that the agent only suggests questions its data can answer: no question
about energy use when few buildings have meter readings, none about boilers when no record mentions them. Only counts of
buildings are read, never their values, and only among the buildings the user may see.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from django.core.cache import cache
from django.db.models import Count

from seed.agent import benchmarks, peers, search
from seed.agent.columns import number_expression, value_expression
from seed.agent.metrics import METRICS, metric_data
from seed.agent.reports import levels_of
from seed.models import PropertyView

MIN_BUILDINGS = 3  # the fewest buildings that make an answer worth showing
MIN_SHARE = 0.1  # of the buildings, that a measure compared across them needs to say something
CACHE_SECONDS = 300

# What the records are searched for, as people name it, and the words that find it. A word of three letters would match inside
# others (led in installed), so the short ones are left out.
EQUIPMENT = {
    "boilers": ("boiler",),
    "chillers": ("chiller",),
    "heat pumps": ("heat pump",),
    "solar panels": ("solar", "photovoltaic"),
    "cooling towers": ("cooling tower",),
    "rooftop units": ("rooftop unit",),
    "economizers": ("economizer",),
    "LED lighting": ("led lighting",),
}

# The columns a starter question or an example of the follow-ups is about
COLUMNS = ("site_eui", "source_eui", "gross_floor_area", "year_built", "property_type")


def enough(count: int, total: int) -> bool:
    """Whether this many of the buildings are enough for a measure that is compared across them (energy use, a column)"""
    return total > 0 and count >= min(MIN_BUILDINGS, total) and count >= total * MIN_SHARE


def present(count: int, total: int) -> bool:
    """Whether this many of the buildings are enough for there to be something to find (equipment, a label)"""
    return total > 0 and count >= min(MIN_BUILDINGS, total)


@dataclass(frozen=True)
class Insight:
    """What the buildings a user may see have enough of, in the names that questions say they need (see `has`)"""

    total: int = 0
    facts: frozenset[str] = frozenset()
    equipment: tuple[str, ...] = field(default=())  # the kinds of equipment the records mention, in EQUIPMENT's order

    def has(self, *needs: str) -> bool:
        """Whether every need is met: meters, access_levels, column:<name>, equipment:<name>, or label:<lower case name>"""
        return all(need in self.facts for need in needs)

    @property
    def metered(self) -> bool:
        return "meters" in self.facts

    @property
    def reports(self) -> bool:
        return "access_levels" in self.facts


def filled(views, organization, columns: Sequence[dict]) -> dict[str, int]:
    """How many of the buildings have a value for each column, by the column's `name`, in one query"""
    if not columns:
        return {}
    counts = views.aggregate(**{f"c{index}": Count(value_expression(organization, column)) for index, column in enumerate(columns)})
    return {column["name"]: counts[f"c{index}"] for index, column in enumerate(columns)}


def labelled(views) -> dict[str, int]:
    """How many of the buildings have each label, by its lower case name"""
    rows = views.order_by().filter(labels__isnull=False).values("labels__name").annotate(count=Count("id", distinct=True))
    return {row["labels__name"].strip().lower(): row["count"] for row in rows}


def measured(views, cycle, total: int) -> tuple[bool, tuple[str, ...]]:
    """(whether enough buildings have a year of meter readings, the kinds of equipment the records mention): the slow part"""
    data = metric_data(METRICS["annual_energy"], views.values("property_id"), cycle)
    equipment = tuple(name for name, terms in EQUIPMENT.items() if present(len(search.mentioning(views, terms)), total))
    return data is not None and enough(len(data.values), total), equipment


def benchmarkable(views, organization, columns: Sequence[dict], total: int) -> bool:
    """Whether enough buildings have a site EUI and a property type that the benchmark data has a distribution for"""
    fields = peers.fields_of(columns)
    if fields.eui is None or fields.kind is None:
        return False
    rows = (
        views.order_by()
        .annotate(kind=value_expression(organization, fields.kind), eui=number_expression(organization, fields.eui))
        .filter(eui__isnull=False)
        .values("kind")
        .annotate(count=Count("id"))
    )
    covered = 0
    for row in rows:
        kind = benchmarks.resolve_type(row["kind"])
        if kind is not None and benchmarks.find_row(kind) is not None:
            covered += row["count"]
    return enough(covered, total)


def insight_of(organization, access_level_instance, cycle, columns: Sequence[dict], views=None, scope: str = "") -> Insight:
    """
    What the buildings of the cycle that a user at the access level instance may see have enough of: those among `views` if
    given, and `scope` tells them from the others for what is kept for a while
    """
    if views is None:
        views = PropertyView.objects.visible_to(organization.id, access_level_instance, cycle)
    total = views.count()
    key = f"agent:insight:{organization.id}:{access_level_instance.id}:{cycle.id}" + (f":{scope}" if scope else "")
    found = cache.get(key)
    if found is None:
        found = measured(views, cycle, total)
        cache.set(key, found, CACHE_SECONDS)
    metered, equipment = found

    facts = {f"equipment:{name}" for name in equipment}
    if metered:
        facts.add("meters")
    if levels_of(organization):
        facts.add("access_levels")
    facts.update(f"label:{name}" for name, count in labelled(views).items() if present(count, total))
    named = [column for column in columns if not column["related"] and not column["is_extra_data"] and column["column_name"] in COLUMNS]
    counts = filled(views, organization, named)
    facts.update(f"column:{column['column_name']}" for column in named if enough(counts[column["name"]], total))
    if benchmarkable(views, organization, columns, total):
        facts.add("benchmark")
    return Insight(total, frozenset(facts), tuple(equipment))


BENCHMARK_QUESTION = "Where are my buildings compared with national benchmarks for each property type?"

# The questions offered before anyone has asked one, and what each needs. The text is a key the chat translates.
STARTERS = (
    ("Which buildings have EUI > 100?", ("column:site_eui",)),
    (BENCHMARK_QUESTION, ("benchmark",)),
    ("Which buildings have source EUI > 150?", ("column:source_eui",)),
    ("Which buildings are larger than 1,000,000 sqft?", ("column:gross_floor_area",)),
    ("Which buildings have large summer energy use?", ("meters",)),
    ("Which buildings have boilers?", ("equipment:boilers",)),
    ("Which buildings are labeled Compliant and larger than 100,000 sqft?", ("label:compliant", "column:gross_floor_area")),
    ("Give me a breakdown of property types at each access level", ("access_levels", "column:property_type")),
    ("List inconsistencies in property type across all the access levels", ("access_levels", "column:property_type")),
)


def starters(insight: Insight) -> list[str]:
    """The starter questions that the buildings have the data to answer"""
    return [question for question, needs in STARTERS if insight.has(*needs)]
