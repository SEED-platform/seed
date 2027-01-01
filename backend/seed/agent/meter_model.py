"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

A chart of one property's metered energy by month and fuel, with each month's mean outdoor temperature, and, for each fuel
with enough whole months, a change-point model of its average daily use against the outdoor temperature: the CalTRACK billing
model of OpenDSM (formerly OpenEEmeter), which is constant use, three parameters for heating or cooling, or five for both.
SEED computes and describes everything; no language model is asked.
"""

import calendar
import importlib.util
import logging
import math
import re
import warnings
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from django.utils import timezone

from seed.agent import weather
from seed.agent.evidence import WHOLE_MONTH, monthly_energy
from seed.models import Meter, PropertyView

logger = logging.getLogger(__name__)
# OpenDSM logs each data sufficiency rule a model's months break as a warning, with its data (e.g., every missing day). The
# answer already says which rules are broken, in words; only OpenDSM's errors belong in SEED's log
logging.getLogger("eemeter").setLevel(logging.ERROR)

MIN_FIT_MONTHS = 12  # a model needs a year, so that it sees both seasons
MIN_YEAR_MONTHS = 10  # a model of one calendar year needs most of it
WEAK_FIT_R2 = 0.5
KINDS = {"1P": 1, "3PH": 3, "3PC": 3, "5P": 5}  # parameters of each form
MODEL_NAMES = {"1P": "no weather dependence", "3PH": "heating", "3PC": "cooling", "5P": "heating and cooling"}
YEARLY_QUESTION = "Show the change-point model for each year"
YEARLY_OFFER = "Would you like to see a change-point model for each year, to see how they are changing?"
MODEL_QUESTION = "Create a change-point model of the meter data"

_METER_WORDS = re.compile(
    r"\b(?:meters?|metered|utility (?:data|bills?|use)|(?:energy|electricity|electric|gas|fuel) (?:use|usage|consumption)"
    r"|consumption|monthly (?:energy|use|usage))\b",
    re.IGNORECASE,
)
_PLOT_WORDS = re.compile(r"\b(?:plot|chart|graph|show|visuali[sz]e)\b", re.IGNORECASE)
_YEARLY = re.compile(r"\b(?:(?:each|every|per|by) year|yearly|annual(?:ly)?|year by year|over the years)\b", re.IGNORECASE)
_CHANGE_POINT = re.compile(r"\bchange[- ]?points?\b|\binverse model|\bweather[- ](?:normali[sz]|regression|sensitiv)", re.IGNORECASE)


def meter_intent(question: str) -> bool:
    """Whether the question asks to plot the meter data or for a change-point model of it"""
    return bool(_CHANGE_POINT.search(question)) or bool(_PLOT_WORDS.search(question) and _METER_WORDS.search(question))


def model_intent(question: str) -> bool:
    """
    Whether the question asks for change-point models, not only for a plot of the meter data: by name, or as a model of each
    year
    """
    return bool(_CHANGE_POINT.search(question)) or bool(_YEARLY.search(question) and re.search(r"\bmodels?\b", question, re.IGNORECASE))


@dataclass(frozen=True)
class ChangePointModel:
    """Average daily use (kBtu/day) against the outdoor temperature (°F), as OpenDSM's CalTRACK billing model fits it"""

    kind: str  # 1P, 3PH, 3PC or 5P
    intercept: float  # the baseload: use that does not depend on the weather
    heating_slope: float | None  # more use for each °F below the heating change point
    heating_change_point: float | None
    cooling_slope: float | None  # more use for each °F above the cooling change point
    cooling_change_point: float | None
    r2: float
    cv_rmse: float
    months: int
    # The CalTRACK data sufficiency rules the months do not meet; the model is fitted anyway, to describe them
    issues: tuple[str, ...] = ()

    def predict(self, temperature: float) -> float:
        value = self.intercept
        if self.heating_change_point is not None:
            value += (self.heating_slope or 0.0) * max(self.heating_change_point - temperature, 0.0)
        if self.cooling_change_point is not None:
            value += (self.cooling_slope or 0.0) * max(temperature - self.cooling_change_point, 0.0)
        return value


# OpenDSM's model types, as the forms of ASHRAE's Inverse Modeling Toolkit
_KIND_OF_TYPE = {"tidd": "1P", "hdd_tidd": "3PH", "tidd_cdd": "3PC", "hdd_tidd_cdd": "5P"}
# How the CalTRACK data sufficiency rules a model's months break are put to the user
_ISSUES = {
    "incorrect_number_of_total_days": "CalTRACK fits a model to one year, and these months span a different period",
    "offcycle_reads_in_billing_monthly_data": "some months are missing",
    "too_many_days_with_missing_observed_data": "too many days have no meter reading",
    "too_many_days_with_missing_temperature_data": "too many days have no temperature",
    "too_many_days_with_missing_joint_data": "too many days lack a reading or a temperature",
    "missing_monthly_temperature_data": "some months lack temperatures for more than a tenth of their days",
    "missing_monthly_observed_data": "some months lack readings for more than a tenth of their days",
    "missing_monthly_joint_data": "some months lack a reading or a temperature for more than a tenth of their days",
    "extreme_values_detected": "some months are extreme values worth checking",
    "negative_observed_values": "some readings are negative",
}


def fit_change_point(
    uses: dict[date, float], hourly: pd.Series, *, min_months: int = MIN_FIT_MONTHS, is_electricity: bool = False
) -> ChangePointModel | None:
    """
    The CalTRACK billing model (OpenDSM, formerly OpenEEmeter) of a fuel's monthly use (kBtu, keyed by the month's first day)
    against the hourly outdoor temperature (°F); months missing between the first and last count as gaps. None with fewer
    than `min_months` months, or when OpenDSM cannot fit one. A model is fitted even when the months break CalTRACK's data
    sufficiency rules (e.g., more than a year): it describes them, and `issues` says which rules they break.
    """
    months = sorted(month for month, use in uses.items() if use is not None and math.isfinite(use))
    if len(months) < min_months or sum(uses[month] for month in months) <= 0:
        return None
    tz = pd.DatetimeIndex(hourly.index).tz
    first, last = months[0], months[-1]
    span = pd.date_range(pd.Timestamp(first), pd.Timestamp(_next_month(last)), freq="MS", tz=tz)
    # A billing series ends with the start of the period after the last; its value is not used
    observed = pd.Series([uses.get(month.date(), np.nan) for month in span[:-1]] + [0.0], index=span, dtype=float)
    temperature = hourly[(hourly.index >= span[0]) & (hourly.index < span[-1])]
    try:
        # Imported when a model is fitted, not with the module: OpenDSM loads numba, which compiles functions into a cache as it
        # is imported, and every web and worker process that loads the agent's views would otherwise pay for it at start
        from opendsm.eemeter import BillingBaselineData, BillingModel

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = BillingBaselineData.from_series(observed, temperature, is_electricity_data=is_electricity)
            fitted = BillingModel().fit(data, ignore_disqualification=True).to_dict()
    except Exception:
        logger.exception("OpenDSM could not fit a change-point model")
        return None
    submodel = next(iter(fitted["submodels"].values()))
    coefficients, metrics = submodel["coefficients"], fitted["info"]["metrics"]
    kind = _KIND_OF_TYPE.get(str(getattr(coefficients["model_type"], "value", coefficients["model_type"])))
    if kind is None:
        return None
    heating = kind in ("3PH", "5P")
    cooling = kind in ("3PC", "5P")
    return ChangePointModel(
        kind=kind,
        intercept=float(coefficients["intercept"]),
        heating_slope=abs(float(coefficients["hdd_beta"])) if heating else None,
        heating_change_point=float(coefficients["hdd_bp"]) if heating else None,
        cooling_slope=abs(float(coefficients["cdd_beta"])) if cooling else None,
        cooling_change_point=float(coefficients["cdd_bp"]) if cooling else None,
        r2=_finite(metrics.get("r_squared")),
        cv_rmse=_finite(metrics.get("cvrmse_adj")),
        months=len(months),
        issues=tuple(dict.fromkeys(_issue(warning) for warning in data.disqualification)),
    )


def _issue(warning) -> str:
    name = str(getattr(warning, "qualified_name", "")).rsplit(".", 1)[-1]
    return _ISSUES.get(name) or str(getattr(warning, "description", name)).rstrip(".")


def _finite(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _next_month(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


def describe(fuel: str, model: ChangePointModel, period: str = "") -> str:
    """The model in a sentence, then `period` (what it was fitted to), then how far to trust it"""
    fit = f"R² {model.r2:.2f}, CV(RMSE) {model.cv_rmse:.0%}, from {model.months} months"
    if model.kind == "1P":
        text = f"**{fuel}**: no weather dependence: about {model.intercept:,.0f} kBtu/day whatever the temperature ({fit})."
    else:
        parts = [f"baseload {model.intercept:,.0f} kBtu/day"]
        if model.heating_change_point is not None:
            parts.append(f"below {model.heating_change_point:.0f} °F, use rises {model.heating_slope:,.1f} kBtu/day for each °F colder")
        if model.cooling_change_point is not None:
            parts.append(f"above {model.cooling_change_point:.0f} °F, use rises {model.cooling_slope:,.1f} kBtu/day for each °F warmer")
        text = f"**{fuel}**: {MODEL_NAMES[model.kind]} model ({KINDS[model.kind]} parameters): " + "; ".join(parts) + f" ({fit})."
    if period:
        text += f" {period}"
    if model.kind != "1P" and model.r2 < WEAK_FIT_R2:
        text += " The fit is weak: the weather explains little of this fuel's use."
    if model.issues:
        text += f" Outside CalTRACK's data sufficiency rules ({'; '.join(model.issues)}), so take it as a description, not a baseline."
    return text


def _location(property_view: PropertyView) -> tuple[float, float] | None:
    state = property_view.state
    if state.latitude is not None and state.longitude is not None:
        return float(state.latitude), float(state.longitude)
    if state.long_lat is not None:
        return float(state.long_lat.y), float(state.long_lat.x)
    return None


def _label(month: date) -> str:
    return month.strftime("%b %Y")


def can_fit() -> bool:
    """Whether OpenDSM, which fits the models, is installed (it has no build for Intel Macs)"""
    return importlib.util.find_spec("opendsm") is not None


def yearly_intent(question: str) -> bool:
    """Whether the question asks for a model of each year, to see how they change"""
    return bool(_YEARLY.search(question))


def meter_chart(property_view: PropertyView, *, fit: bool = True, by_year: bool = False) -> tuple[dict | None, str, list[str]]:
    """
    (the meter_chart event, or None if the property has no energy meter readings; what it shows, as Markdown; status notes).
    The months are plotted by fuel with the outdoor temperature. With `fit`, each fuel's change-point model is fitted to all
    its whole months with a temperature, or with `by_year` one to each calendar year, to show how the building's response to
    the weather is changing.
    """
    energy = monthly_energy(property_view.property)
    if energy is None:
        return None, "This property has no energy meter readings in SEED, so there is nothing to plot.", []
    months = sorted(energy.usage)
    fuels = sorted({fuel for month in months for fuel in energy.usage[month]})
    notes: list[str] = []
    no_opendsm = fit and not can_fit()
    fit = fit and not no_opendsm

    found: weather.Temperatures | None = None
    temperatures: dict[date, float] = {}
    weather_note = ""
    location = _location(property_view)
    no_model = " and no change-point model" if fit else ""
    if location is None:
        weather_note = f"The property has no latitude and longitude in SEED, so there are no outdoor temperatures{no_model}."
    elif not weather.enabled():
        weather_note = f"Looking up the weather is turned off on this server, so there are no outdoor temperatures{no_model}."
    else:
        notes.append("Looking up hourly outdoor temperatures at the nearest weather station…")
        try:
            found = weather.hourly_temperatures(*location, months[0], months[-1], timezone.get_current_timezone())
            temperatures = weather.monthly_means(found.hourly)
        except weather.WeatherError as exc:
            weather_note = f"{exc} There is no change-point model." if fit else str(exc)

    models: list[dict] = []
    lines = [
        (
            f"Metered energy use of this building by month and fuel, in kBtu: {len(months)} months, {_label(months[0])} to "
            f"{_label(months[-1])}."
        )
    ]
    partial = [month for month in months if not energy.is_whole(month, energy.usage[month])]
    if partial:
        left_out = " and left out of the model of the fuel" if fit else ""
        lines.append(f"{len(partial)} of the months have readings for only part of the month; they are marked{left_out}.")
    for fuel in fuels:
        missing = sum(fuel not in energy.usage[month] for month in months)
        if missing:
            lines.append(
                f"{fuel} has no readings in {missing} of the months: they are shown without it, which does not mean that none was used."
            )
    if found is None:
        lines.append(weather_note)
    elif not fit:
        lines.append(f"Outdoor temperatures are monthly means of hourly observations from {found.source}.")
    else:
        notes.append("Fitting change-point models…")
        lines.append(
            f"Outdoor temperatures are hourly observations from {found.source}. Each model is OpenDSM's CalTRACK billing "
            "model (formerly OpenEEmeter) of the fuel's average daily use against the outdoor temperature."
        )
        for fuel in fuels:
            usable = [
                month
                for month in months
                if month in temperatures and energy.fuel_coverage[month].get(fuel, 0.0) >= WHOLE_MONTH and fuel in energy.usage[month]
            ]
            if by_year:
                lines.append(_yearly(fuel, usable, energy.usage, found.hourly, temperatures, models))
                continue
            model = _fit(fuel, usable, energy.usage, found.hourly)
            if model is None:
                lines.append(
                    f"**{fuel}**: {len(usable)} whole months with temperatures, and a model needs {MIN_FIT_MONTHS}, so none was fitted."
                )
                continue
            lines.append(describe(fuel, model, f"Fitted to all of them, {_label(usable[0])} to {_label(usable[-1])}."))
            models.append(_model_event(fuel, model, usable, energy.usage, temperatures))
        if models:
            lines.append(
                "The baseload is use that does not depend on the weather (lighting, plug loads, hot water); a heating or cooling "
                "slope is how strongly use follows the outdoor temperature beyond its change point. R² and CV(RMSE) are OpenDSM's, "
                "computed on daily values, so they run lower than a fit to the monthly points in the chart would."
            )
            if not by_year:
                lines.append(YEARLY_OFFER)
    if no_opendsm:
        lines.append("Change-point models are not available on this server, because OpenDSM, which fits them, is not installed.")

    event = {
        "type": "meter_chart",
        "unit": "kBtu",
        "temperature_unit": "°F",
        "weather": found.source if found is not None else None,
        "fuels": fuels,
        "months": [
            {
                "month": month.strftime("%Y-%m"),
                "label": _label(month),
                "partial": month in partial,
                "temperature": round(temperatures[month], 1) if month in temperatures else None,
                # Without the fuels that have no readings in the month
                "values": {fuel: round(value, 1) for fuel, value in sorted(energy.usage[month].items())},
            }
            for month in months
        ],
        "models": models,
    }
    return event, "\n\n".join(lines), notes


def _fit(fuel: str, months: list[date], usage: dict[date, dict[str, float]], hourly: pd.Series, *, min_months: int = MIN_FIT_MONTHS):
    uses = {month: usage[month][fuel] for month in months}
    return fit_change_point(uses, hourly, min_months=min_months, is_electricity=fuel in _ELECTRICITY)


# OpenDSM treats a month of no electricity as missing, not as no use
_ELECTRICITY = {str(label) for _, label in Meter.ENERGY_TYPES if str(label).startswith("Electric")}


def _cell(value: float | None, pattern: str) -> str:
    return "-" if value is None else format(value, pattern)


def _yearly(
    fuel: str,
    usable: list[date],
    usage: dict[date, dict[str, float]],
    hourly: pd.Series,
    temperatures: dict[date, float],
    models: list[dict],
) -> str:
    """A model of the fuel for each calendar year with enough whole months, as a table, and how the first and last differ"""
    fitted: list[tuple[int, ChangePointModel]] = []
    skipped: list[str] = []
    for year in sorted({month.year for month in usable}):
        in_year = [month for month in usable if month.year == year]
        model = _fit(fuel, in_year, usage, hourly, min_months=MIN_YEAR_MONTHS)
        if model is None:
            skipped.append(f"{year} ({len(in_year)} months)")
            continue
        fitted.append((year, model))
        models.append({**_model_event(fuel, model, in_year, usage, temperatures), "year": year})
    if not fitted:
        return f"**{fuel}**: no year has the {MIN_YEAR_MONTHS} whole months with temperatures a yearly model needs."
    rows = [
        f"**{fuel}**, a model for each year:",
        "",
        (
            "| Year | Model | Baseload (kBtu/day) | Heating below (°F) | Heating slope (kBtu/day/°F) | Cooling above (°F) "
            "| Cooling slope (kBtu/day/°F) | R² |"
        ),
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for year, model in fitted:
        rows.append(
            f"| {year} | {MODEL_NAMES[model.kind]} | {_cell(model.intercept, ',.0f')} | {_cell(model.heating_change_point, '.0f')} "
            f"| {_cell(model.heating_slope, ',.1f')} | {_cell(model.cooling_change_point, '.0f')} | {_cell(model.cooling_slope, ',.1f')} "
            f"| {model.r2:.2f} |"
        )
    text = "\n".join(rows)
    if skipped:
        text += f"\n\nToo few whole months for a model: {', '.join(skipped)}."
    issues = sorted({issue for _, model in fitted for issue in model.issues})
    if issues:
        text += f"\n\nSome years are outside CalTRACK's data sufficiency rules ({'; '.join(issues)}); take those as descriptions."
    (first_year, first), (last_year, last) = fitted[0], fitted[-1]
    if len(fitted) > 1 and first.kind != last.kind:
        text += (
            f"\n\nThe baseloads of {first_year} and {last_year} are not compared, as their models are of different kinds "
            f"({MODEL_NAMES[first.kind]}, and {MODEL_NAMES[last.kind]})."
        )
    elif len(fitted) > 1 and any(model.kind != "1P" and model.r2 < WEAK_FIT_R2 for model in (first, last)):
        text += f"\n\nThe baseloads of {first_year} and {last_year} are not compared, as the weather explains little of the use in a model."
    elif len(fitted) > 1 and first.intercept > 0:
        change = last.intercept / first.intercept - 1
        text += (
            f"\n\nFrom {first_year} to {last_year} the baseload went from {first.intercept:,.0f} to {last.intercept:,.0f} kBtu/day "
            f"({change:+.0%})."
        )
    return text


def _days(month: date) -> int:
    return calendar.monthrange(month.year, month.month)[1]


def _model_event(
    fuel: str, model: ChangePointModel, months: list[date], usage: dict[date, dict[str, float]], temperatures: dict[date, float]
) -> dict:
    xs = [temperatures[month] for month in months]
    knots = sorted({min(xs), max(xs), *(point for point in (model.heating_change_point, model.cooling_change_point) if point is not None)})
    knots = [knot for knot in knots if min(xs) <= knot <= max(xs)]
    return {
        "fuel": fuel,
        "kind": model.kind,
        "intercept": round(model.intercept, 2),
        "heating_slope": None if model.heating_slope is None else round(model.heating_slope, 3),
        "heating_change_point": None if model.heating_change_point is None else round(model.heating_change_point, 1),
        "cooling_slope": None if model.cooling_slope is None else round(model.cooling_slope, 3),
        "cooling_change_point": None if model.cooling_change_point is None else round(model.cooling_change_point, 1),
        "r2": round(model.r2, 3),
        "cv_rmse": round(model.cv_rmse, 3),
        "months": model.months,
        "issues": list(model.issues),
        "points": [
            {
                "month": month.strftime("%Y-%m"),
                "temperature": round(temperatures[month], 1),
                "value": round(usage[month][fuel] / _days(month), 2),
            }
            for month in months
        ],
        "line": [{"temperature": round(knot, 1), "value": round(model.predict(knot), 2)} for knot in knots],
    }
