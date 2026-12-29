"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Hourly outdoor temperatures at a building's location, from the nearest NOAA weather station with good data (Global Historical
Climatology Network hourly, public domain), found and loaded by OpenDSM's EEweather. Only the location, rounded to about a
kilometer, and the dates are used to choose the station and its data; EEweather keeps what it downloads in its own cache. The
administrator turns the lookup off with SEED_AGENT_WEATHER_ENABLED = False.
"""

import calendar
import logging
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import pandas as pd
import requests
from django.conf import settings

# EEweather refreshes its station list in a background thread unless told not to; a web server should not start one on its own
os.environ.setdefault("EEWEATHER_AUTO_UPDATE", "0")
import eeweather
from eeweather.exceptions import EEWeatherError

logger = logging.getLogger(__name__)

SOURCE = "NOAA hourly weather observations (GHCNh)"
# Two decimal places of a degree are about a kilometer: enough for the weather, and less precise than the address
PLACES = 2
# Of a month's hours, how many need a temperature for the month to have one
WHOLE_MONTH = 0.9


class WeatherError(Exception):
    """The temperatures could not be had; the message says why, for the user"""


@dataclass(frozen=True)
class Temperatures:
    hourly: pd.Series  # °F, indexed by the hour in the requested timezone
    source: str  # where they are from, e.g. the station and how far away it is


def enabled() -> bool:
    return bool(getattr(settings, "SEED_AGENT_WEATHER_ENABLED", True))


def rounded(latitude: float, longitude: float) -> tuple[float, float]:
    return round(latitude, PLACES), round(longitude, PLACES)


def hourly_temperatures(latitude: float, longitude: float, first: date, last: date, tz) -> Temperatures:
    """
    The outdoor temperature (°F) of each hour from the start of the month of `first` to the end of the month of `last` (or
    now), in timezone `tz`. Hours without an observation are NaN. Raises WeatherError.
    """
    if not enabled():
        raise WeatherError("Looking up the weather is turned off on this server.")
    latitude, longitude = rounded(latitude, longitude)
    start = datetime.combine(first.replace(day=1), time(), tzinfo=tz)
    after = datetime.combine(last.replace(day=calendar.monthrange(last.year, last.month)[1]) + timedelta(days=1), time(), tzinfo=tz)
    end = min(after, datetime.now(UTC))
    if end <= start:
        raise WeatherError("There are no outdoor temperatures for these months yet.")
    location = eeweather.WeatherLocation(latitude, longitude)
    try:
        frame, _ = location.load_data(start.astimezone(UTC), end.astimezone(UTC), variables=("temperature",))
    except (EEWeatherError, requests.RequestException, OSError, ValueError, KeyError) as exc:
        logger.warning("SEED Agent weather lookup failed: %s", exc)
        raise WeatherError("The weather service could not be reached, so there are no outdoor temperatures.") from exc
    celsius = frame["temperature"] if "temperature" in frame else pd.Series(dtype=float)
    if celsius.notna().sum() == 0:
        raise WeatherError("No weather station near the building has temperatures for these months.")
    hourly = (celsius * 9 / 5 + 32).tz_convert(tz)
    return Temperatures(hourly=hourly, source=_source(location))


def _source(location) -> str:
    provenance = (getattr(location, "provenance", None) or {}).get("ghcnh")
    station, meters = getattr(provenance, "station_id", None), getattr(provenance, "distance_meters", None)
    if station is None or meters is None:
        return SOURCE
    return f"{SOURCE}, station {station}, {meters / 1000:.1f} km from the building"


def monthly_means(hourly: pd.Series) -> dict[date, float]:
    """The mean temperature of each month that has a temperature for most of its hours, keyed by the month's first day"""
    result: dict[date, float] = {}
    index = pd.DatetimeIndex(hourly.index)
    for month, values in hourly.groupby([index.year, index.month]):
        year, number = month  # ty: ignore[not-iterable]
        hours = calendar.monthrange(int(year), int(number))[1] * 24
        if values.notna().sum() >= WHOLE_MONTH * hours:
            result[date(int(year), int(number), 1)] = float(values.mean())
    return result
