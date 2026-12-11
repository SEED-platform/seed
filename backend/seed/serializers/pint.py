"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Collects the various utility functions for doing a last-moment collapse of the
Pint-aware values/columns to raw floats before sending them out over the API.
Generally this collapsing relies on having access to the organization, since
that's where the display preference lives.
"""

import re
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from quantityfield.units import ureg
from rest_framework import serializers

# Update the registry's definition for year
# Updating pint from 0.9 resulted in a change in the symbol from 'year' to 'a'
# see: https://github.com/hgrecco/pint/commit/3ad5c2bb24ca92cb69353af9a84458da9bebc8f3#diff-cc2784e7cfe7c2d896ae4ec1ef1563eed99bed539cb02f5a0f00e276dab48fe5R125
# Symbols are used when doing the pretty, shortened formatting (i.e., '{:~P}'.format(...))
# which SEED uses when creating display names for columns.
# Thus we go back to 'year' by copying the current year definition from
# https://github.com/hgrecco/pint/blob/636961a8ac988f5af25799ffdd041da725554bfb/pint/default_en.txt#L174
# but use `_` for the symbol name in the definition below
ureg.define("year = 365.25 * day = _ = yr = julian_year")

AREA_DIMENSIONALITY = "[length] ** 2"
EUI_DIMENSIONALITY = "[mass] / [time] ** 3"
GHG_DIMENSIONALITY = "[mass] / [time]"
GHG_INTENSITY_DIMENSIONALITY = "[mass] / [length] ** 2 / [time]"
WUI_DIMENSIONALITY = "[length] / [time]"  # kgal/ft2/year => length3/length2/time => length/time3
WATER_USE_DIMENSIONALITY = "[length] ** 3 / [time]"

AREA_DEFAULT_UNITS = "ft**2"
EUI_DEFAULT_UNITS = "kBtu/ft**2/year"
GHG_DEFAULT_UNITS = "MtCO2e/year"
GHG_INTENSITY_DEFAULT_UNITS = "kgCO2e/ft**2/year"
WUI_DEFAULT_UNITS = "gal/ft**2/year"
WATER_USE_DEFAULT_UNITS = "kgal/year"

DEFAULT_UNITS = {
    "area": AREA_DEFAULT_UNITS,
    "eui": EUI_DEFAULT_UNITS,
    "ghg": GHG_DEFAULT_UNITS,
    "ghg_intensity": GHG_INTENSITY_DEFAULT_UNITS,
    "wui": WUI_DEFAULT_UNITS,
    "water_use": WATER_USE_DEFAULT_UNITS,
}


def to_raw_magnitude(obj):
    return f"{obj.magnitude:.2f}"


def get_dimensionality(quantity_object):
    return str(quantity_object.dimensionality)


def display_units(org, quantity):
    """The organization's display units for a Quantity, or its own units"""
    # make extensible / field name agnostic by just branching on the dimensionality
    # and not the field name (e.g., 'gross_floor_area') ... the dimensionality gets
    # enforced separately by the django pint column type
    pint_specs = {
        EUI_DIMENSIONALITY: org.display_units_eui or EUI_DEFAULT_UNITS,
        AREA_DIMENSIONALITY: org.display_units_area or AREA_DEFAULT_UNITS,
        GHG_DIMENSIONALITY: org.display_units_ghg or GHG_DEFAULT_UNITS,
        GHG_INTENSITY_DIMENSIONALITY: org.display_units_ghg_intensity or GHG_INTENSITY_DEFAULT_UNITS,
        WUI_DIMENSIONALITY: org.display_units_wui or WUI_DEFAULT_UNITS,
        WATER_USE_DIMENSIONALITY: org.display_units_water_use or WATER_USE_DEFAULT_UNITS,
    }
    return pint_specs.get(get_dimensionality(quantity), quantity.units)


def collapse_unit(org, x):
    """
    Collapse a Quantity object present down to a straight Float, per the
    preferences of the organization supplied (or the base units). Generally
    used to hide the fact of Quantities from Angular.
    """
    if isinstance(x, ureg.Quantity):
        converted_value = x.to(display_units(org, x)).magnitude
        return round(converted_value, org.display_decimal_places)
    elif isinstance(x, list):
        # recurse out to collapse a dict for eg. the `related` key that
        # contains properties when the pt_dict is for a taxlot and vice-versa
        return [apply_display_unit_preferences(org, y) for y in x]
    else:
        return x


def apply_display_unit_preferences(org, pt_dict):
    """
    take a dict of property/taxlot data just before it gets sent off across the
    API and collapse any Quantity objects present down to a straight float, per
    the organization preferences.
    """
    # skip non dictionary values
    if not isinstance(pt_dict, dict):
        return pt_dict
    converted_dict = {k: collapse_unit(org, v) for k, v in pt_dict.items()}

    return converted_dict


def pretty_units(quantity):
    """
    hack; can lose it when Pint gets something like a "{:~U}" format code
    see https://github.com/hgrecco/pint/pull/231
    """
    return f"{quantity:~P}".split(" ")[1]


def pretty_units_from_spec(unit_spec):
    quantity = 0 * ureg(unit_spec)  # doesn't matter what the number is
    return pretty_units(quantity)


def add_pint_unit_suffix(organization, column, data_key="data_type", display_key="display_name"):
    """
    transforms the displayName coming from `Column.retrieve_all` to add known
    units where applicable,  eg. 'Gross Floor Area' to 'Gross Floor Area (sq.
    ft.)', using the organization's unit preferences.
    """

    def format_column_name(column_name, unit_spec):
        display_units = pretty_units_from_spec(unit_spec)
        # strip the suffix; shouldn't have to do this when we've swapped over
        # the columns. The mere presence of a unit suffix will tell us in the UI
        # that this is a Pint-aware column
        stripped_name = re.sub(r" \(pint\)$", "", column_name, flags=re.IGNORECASE)
        return stripped_name + f" ({display_units})"

    if data_key not in column:
        data_key = "dataType"
    if display_key not in column:
        display_key = "displayName"

    try:
        if column[data_key] == "area":
            column[display_key] = format_column_name(column[display_key], organization.display_units_area)
        elif column[data_key] == "eui":
            column[display_key] = format_column_name(column[display_key], organization.display_units_eui)
        elif column[data_key] == "ghg":
            column[display_key] = format_column_name(column[display_key], organization.display_units_ghg)
        elif column[data_key] == "ghg_intensity":
            column[display_key] = format_column_name(column[display_key], organization.display_units_ghg_intensity)
        elif column[data_key] == "water_use":
            column[display_key] = format_column_name(column[display_key], organization.display_units_water_use)
        elif column[data_key] == "wui":
            column[display_key] = format_column_name(column[display_key], organization.display_units_wui)
    except KeyError:
        pass  # no transform needed if we can't detect dataType, nbd

    return column


class PintJSONEncoder(DjangoJSONEncoder):
    """
    Converts pint Quantity objects for Angular's benefit.
    # TODO handle unit conversion on the server per-org
    """

    def default(self, obj):
        if isinstance(obj, ureg.Quantity):
            return to_raw_magnitude(obj)
        return super().default(obj)


# e.g., '67,936', '-1,234.5'
NUMBER_WITH_THOUSANDS_REGEX = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d*)?$")


class PintQuantitySerializerField(serializers.Field):
    """
    Serialize the Pint quantity for use in rest framework
    """

    default_error_messages = {"invalid": "A valid number is required."}

    def to_representation(self, obj):
        if isinstance(obj, ureg.Quantity):
            if isinstance(self.root.instance, list):
                state = self.root.instance[0] if self.root.instance else None
            else:
                state = self.root.instance
            try:
                org = state.organization
            except AttributeError:
                try:
                    # some objects store it under 'state'
                    org = state.state.organization
                except AttributeError:
                    # some objects store it under 'property_state' (like 'AnalysisPropertyView')
                    org = state.property_state.organization
            value = collapse_unit(org, obj)
            return value
        else:
            return obj

    def to_internal_value(self, data):
        # get the field off of the database table to get the base units
        field = self.root.Meta.model._meta.get_field(self.field_name)
        data = self._parse_number(data)
        if data is None:
            return None

        try:
            org = self.root.instance.organization

            if field.base_units == "kBtu/ft**2/year":
                data = float(data) * ureg(org.display_units_eui)
            elif field.base_units == "ft**2":
                data = float(data) * ureg(org.display_units_area)
            elif field.base_units == "kgCO2/ft**2/year":
                # not sure that this is used anywhere, but it's here just in case
                data = float(data) * ureg(org.display_units_ghg_intensity)
            elif field.base_units == "MtCO2e/year":
                # not sure that this is used anywhere, but it's here just in case
                data = float(data) * ureg(org.dispaly_units_ghg)
            else:
                # This shouldn't happen unless we're supporting a new pints_unit QuantityField.
                data = float(data) * ureg(field.base_units)
        except AttributeError:
            data = float(data) * ureg(field.base_units)

        return data

    def _parse_number(self, data):
        """
        A number from a number or text, which may group thousands with commas (e.g., '67,936'), or None for blank text.
        Other text is a validation error, rather than saved as blank
        """
        if isinstance(data, bool):
            self.fail("invalid")
        if isinstance(data, int | float | Decimal):
            return float(data)
        if isinstance(data, str):
            text = data.strip()
            if not text:
                return None
            if NUMBER_WITH_THOUSANDS_REGEX.match(text):
                text = text.replace(",", "")
            try:
                return float(text)
            except ValueError:
                pass
        self.fail("invalid")
