"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Inventory columns as the SEED Agent sees them: which ones a question can use, their values as the grid shows them, and the
units they are shown in. Filtering itself is left to `InventoryFilter`, so the agent filters exactly as the inventory grid does.
"""

import re
from typing import Any

from django.db.models import Aggregate, Count, FloatField, TextField
from django.db.models.functions import Cast
from quantityfield.units import ureg

from seed.models import Column, PropertyState
from seed.serializers.pint import apply_display_unit_preferences, display_units
from seed.utils.v4.inventory_filter import STRING_FIELD_TYPES, InventoryFilter

# Always offered to the model, whatever the question says
DEFAULT_COLUMNS = (
    "property_name",
    "property_type",
    "gross_floor_area",
    "site_eui",
    "source_eui",
    "year_built",
    "address_line_1",
    "city",
    "state",
    "postal_code",
    "total_ghg_emissions",
)
_WORD = re.compile(r"[a-z0-9]+")
# Words of a question and the words of the column names they usually mean ("large" is about floor area, "old" about the year built)
SYNONYMS = {
    "size": {"area", "floor"},
    **dict.fromkeys(
        ("big", "bigger", "biggest", "large", "larger", "largest", "small", "smaller", "smallest"), frozenset({"area", "floor"})
    ),
    "square": {"area", "floor"},
    "sqft": {"area", "floor"},
    "intensity": {"eui"},
    "efficient": {"eui", "score"},
    "efficiency": {"eui", "score"},
    "emission": {"ghg", "emission", "carbon"},
    "carbon": {"ghg", "emission"},
    "co2": {"ghg", "emission"},
    "ghg": {"ghg", "emission"},
    **dict.fromkeys(("old", "older", "oldest", "new", "newer", "newest", "age"), frozenset({"year", "built"})),
    "built": {"year", "built"},
    "constructed": {"year", "built"},
    "where": {"address", "city", "state", "postal"},
    "location": {"address", "city", "state", "postal"},
    "zip": {"postal", "code"},
    "use": {"property", "type"},
    "usage": {"property", "type", "energy"},
    "kind": {"property", "type"},
    "star": {"energy", "score"},
    "rating": {"score"},
}
# Words too common to tie a question to a column's description
COMMON_WORDS = {"a", "an", "and", "are", "by", "do", "for", "from", "have", "in", "is", "me", "most", "of", "on", "or", "show"}
COMMON_WORDS |= {"that", "the", "their", "to", "what", "which", "with", "building", "property", "highest", "lowest", "least"}


def words(text: str) -> set[str]:
    """Lower case words of a text, with a plural "s" removed ("buildings" matches "building")"""
    return {word[:-1] if len(word) > 3 and word.endswith("s") else word for word in _WORD.findall(text.lower())}


def property_columns(organization_id: int) -> list[dict]:
    """The organization's property columns and the related tax lot ones, as `Column.retrieve_all` returns them"""
    return Column.retrieve_all(organization_id, "property", only_used=False, include_related=True)


def filterable_columns(columns: list[dict]) -> list[dict]:
    """The property columns (not the related ones) the grid can filter"""
    inventory_filter = InventoryFilter(request=None)
    return [column for column in columns if not column["related"] and inventory_filter.get_filter_type(column)]


def filter_type(column: dict) -> str | None:
    """'text', 'number', 'date', or 'boolean'"""
    return InventoryFilter(request=None).get_filter_type(column)


def rank_columns(columns: list[dict], question: str, limit: int) -> list[dict]:
    """
    The columns a question most likely refers to: by the question's words in their names, then by what its words usually mean
    (SYNONYMS) in their names and its words in their descriptions, then the default columns
    """
    question_words = words(question)

    def score(column: dict) -> tuple[int, int, int]:
        name = words(column["display_name"]) | words(column["column_name"].replace("_", " "))
        described = words(column.get("column_description") or "") - name - COMMON_WORDS
        direct = question_words & name
        # each word of the question counts once, whether through its meaning or the description
        meant = {word for word in question_words - direct if SYNONYMS.get(word, frozenset()) & name}
        return (len(direct), len(meant | (question_words & described)), int(column["column_name"] in DEFAULT_COLUMNS))

    ranked = sorted(columns, key=score, reverse=True)
    return [column for column in ranked if any(score(column))][:limit]


def display_unit_label(organization, column: dict) -> str:
    """The unit the organization shows a quantity column in ("kBtu/ft²/year"), or an empty string"""
    inventory_filter = InventoryFilter(request=None)
    base_units = inventory_filter.get_base_units(column, inventory_filter.get_field_type(column))
    if not base_units:
        return ""
    units = display_units(organization, 1 * ureg(base_units))
    label = units if isinstance(units, str) else format(units, "~P")
    return label.replace("**2", "²").replace("**3", "³")


def number_expression(organization, column: dict):
    """A database expression for the column's value as a number, in the units and with the rounding the grid shows"""
    inventory_filter = InventoryFilter(request=None)
    inventory_filter.org = organization
    inventory_filter.inventory_type = "property"
    field_type = inventory_filter.get_field_type(column)
    value = inventory_filter.get_value(column, "state__")
    text = value if field_type in STRING_FIELD_TYPES else Cast(value, TextField())
    return inventory_filter.get_number(column, value, text, field_type)


def value_expression(organization, column: dict):
    """A database expression for the column's stored value on a property view's state (text for a text column)"""
    inventory_filter = InventoryFilter(request=None)
    inventory_filter.org = organization
    inventory_filter.inventory_type = "property"
    return inventory_filter.get_value(column, "state__")


class PercentileCont(Aggregate):
    """PostgreSQL's continuous percentile (linear interpolation, like numpy's default) of a fraction between 0 and 1"""

    function = "PERCENTILE_CONT"
    template = "%(function)s(%(fraction)s) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = FloatField()

    def __init__(self, expression, fraction: float, **extra):
        fraction = float(fraction)
        if not 0 <= fraction <= 1:
            raise ValueError("A percentile fraction is between 0 and 1.")
        super().__init__(expression, fraction=repr(fraction), **extra)


def column_percentile(views, organization, column: dict, percent: float) -> float | None:
    """The column's value at `percent` (0-100) among the property views with a value, computed in the database, or None"""
    expression = number_expression(organization, column)
    result = views.annotate(_number=expression).aggregate(value=PercentileCont("_number", percent / 100), count=Count("_number"))
    return result["value"] if result["count"] else None


def state_value(state: PropertyState, column: dict, organization) -> Any:
    """A column's value on a property state as the grid shows it (quantities in the organization's units), or None"""
    name = column["column_name"]
    if column["is_extra_data"]:
        return (state.extra_data or {}).get(name)
    if column["derived_column"]:
        return (state.derived_data or {}).get(name)
    if column["table_name"] != "PropertyState":
        return None
    return apply_display_unit_preferences(organization, {name: getattr(state, name, None)})[name]
