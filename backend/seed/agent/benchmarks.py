"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Where a building's site EUI sits among similar buildings, from the ENERGY STAR Data Explorer distributions that SEED serves
(`/api/v3/benchmark_data/site_eui/`, in kBtu/ft²/year). The data holds five percentiles for each property type, size, age,
climate zone and weekly hours; the curve and the percentile of a building are made from them here, with no model: the agent
only recognizes the question, and SEED reads the building and writes the answer.

The data covers the property types listed in `CATEGORY_OF`, not every type that Portfolio Manager has, so a building whose type
is not in it is told so rather than compared with another type.
"""

import csv
import math
import re
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from statistics import NormalDist

from seed.utils.benchmark_data import SITE_EUI_DATASETS

ALL = "All"
SOURCE = "ENERGY STAR Data Explorer"
UNIT = "kBtu/ft²/year"  # what the data is in
PERCENTS = (5, 25, 50, 75, 95)
PERCENT_FIELDS = ("fifth_percentile", "twenty_fifth_percentile", "median", "seventy_fifth_percentile", "ninety_fifth_percentile")
MIN_SAMPLE = 30  # the fewest buildings a row may be made from: five percentiles of fewer say little
CURVE_Z = 2.6  # how far the curve goes either side of the median, in standard deviations of a normal curve
CURVE_POINTS = 81  # about how many points it is drawn with
SMOOTHING = 0.4  # the density is averaged over this many standard deviations of a normal curve (see `Curve.points`)
KERNEL_REACH = 3  # how many of those the average reaches either side
FINE_POINTS = 241  # what the average is made from

# The size bands of the data, from the floor area (ft²) each starts at, and its age bands, from the year each starts
SIZE_BANDS = (
    (1_000, "1,000 - 4,999"),
    (5_000, "5,000 - 9,999"),
    (10_000, "10,000 - 24,999"),
    (25_000, "25,000 - 49,999"),
    (50_000, "50,000 - 99,999"),
    (100_000, "100,000 - 199,999"),
    (200_000, "200,000 - 499,999"),
    (500_000, "500,000 - 999,999"),
    (1_000_000, "1,000,000+"),
)
AGE_BANDS = (
    (0, "Before 1946"),
    (1946, "1946-1959"),
    (1960, "1960-1979"),
    (1980, "1980-1999"),
    (2000, "2000-2009"),
    (2010, "2010 and after"),
)

# The property types (the data's subtypes, which Portfolio Manager's types are named after) and the category each is in. A
# type with too few buildings for its own distribution is compared with its category.
CATEGORY_OF = {
    "Adult Education": "Education",
    "Ambulatory Surgical Center": "Healthcare",
    "Aquarium": "Entertainment/public assembly",
    "Bank Branch": "Banking/financial services",
    "Bar/Nightclub": "Entertainment/public assembly",
    "Barracks": "Lodging/residential",
    "Bowling Alley": "Entertainment/public assembly",
    "Casino": "Entertainment/public assembly",
    "College/University": "Education",
    "Convenience Store with Gas Station": "Retail",
    "Convenience Store without Gas Station": "Retail",
    "Convention Center": "Entertainment/public assembly",
    "Courthouse": "Public services",
    "Data Center": "Technology/science",
    "Distribution Center": "Warehouse/storage",
    "Drinking Water Treatment & Distribution": "Utility",
    "Enclosed Mall": "Retail",
    "Energy/Power Station": "Utility",
    "Fast Food Restaurant": "Food sales and service",
    "Financial Office": "Banking/financial services",
    "Fire Station": "Public services",
    "Fitness Center/Health Club/Gym": "Entertainment/public assembly",
    "Food Sales": "Food sales and service",
    "Food Service": "Food sales and service",
    "Hospital (General Medical & Surgical)": "Healthcare",
    "Hotel": "Lodging/residential",
    "Ice/Curling Rink": "Entertainment/public assembly",
    "Indoor Arena": "Entertainment/public assembly",
    "K-12 School": "Education",
    "Laboratory": "Technology/science",
    "Library": "Public services",
    "Lifestyle Center": "Retail",
    "Mailing Center/Post Office": "Public services",
    "Manufacturing/Industrial Plant": "Manufacturing/industrial",
    "Medical Office": "Healthcare",
    "Mixed Use Property": "Mixed use",
    "Movie Theater": "Entertainment/public assembly",
    "Multifamily Housing": "Lodging/residential",
    "Museum": "Entertainment/public assembly",
    "Non-Refrigerated Warehouse": "Warehouse/storage",
    "Office": "Office",
    "Other": "Other",
    "Other - Education": "Education",
    "Other - Entertainment/Public Assembly": "Entertainment/public assembly",
    "Other - Lodging/Residential": "Lodging/residential",
    "Other - Public Service": "Public services",
    "Other - Recreation": "Entertainment/public assembly",
    "Other - Restaurant/Bar": "Food sales and service",
    "Other - Retail/Mall": "Retail",
    "Other - Services": "Services",
    "Other - Specialty Hospital": "Healthcare",
    "Other - Stadium": "Entertainment/public assembly",
    "Other - Technology/Science": "Technology/science",
    "Other - Utility": "Utility",
    "Outpatient Rehabilitation/Physical Therapy": "Healthcare",
    "Parking": "Parking",
    "Performing Arts": "Entertainment/public assembly",
    "Personal Services (Health/Beauty, Dry Cleaning, etc.)": "Services",
    "Police Station": "Public services",
    "Pre-school/Daycare": "Education",
    "Prison/Incarceration": "Public services",
    "Race Track": "Entertainment/public assembly",
    "Refrigerated Warehouse": "Warehouse/storage",
    "Residence Hall/Dormitory": "Lodging/residential",
    "Residential Care Facility": "Healthcare",
    "Restaurant": "Food sales and service",
    "Retail Store": "Retail",
    "Self-Storage Facility": "Warehouse/storage",
    "Senior Living Community": "Healthcare",
    "Single Family Home": "Lodging/residential",
    "Social/Meeting Hall": "Entertainment/public assembly",
    "Stadium (Closed)": "Entertainment/public assembly",
    "Stadium (Open)": "Entertainment/public assembly",
    "Strip Mall": "Retail",
    "Supermarket/Grocery Store": "Food sales and service",
    "Swimming Pool": "Entertainment/public assembly",
    "Transportation Terminal/Station": "Public services",
    "Urgent Care/Clinic/Other Outpatient": "Healthcare",
    "Vehicle Dealership": "Retail",
    "Vehicle Repair Services": "Services",
    "Veterinary Office": "Office",
    "Vocational School": "Education",
    "Wastewater Treatment Plant": "Utility",
    "Wholesale Club/Supercenter": "Retail",
    "Worship Facility": "Religious worship",
    "Zoo": "Entertainment/public assembly",
}
# Names that Portfolio Manager has used, or an import spells, for a type of the data
ALIASES = {"automobile dealership": "Vehicle Dealership", "other - public services": "Other - Public Service"}

# What asks to see where buildings sit among similar ones. These are words of no other question the agent answers (a filter on
# EUI, a report, a chart over time), so that this is never mistaken for one of them.
_INTENT = re.compile(
    r"\bbenchmark(?:s|ed|ing)?\b|\bdata explorer\b|\bnational (?:median|average|distribution|peers?)\b"
    r"|\b(?:similar|comparable|peer) (?:buildings?|properties|property types?|building types?)\b"
    r"|\b(?:fit|fits|sit|sits|rank|ranks|stand|stands)\b.{0,40}\b(?:among|against|versus|vs\.?|compared|relative"
    r"|within (?:their|its|the|my|our) (?:property types?|building types?|peers?|peer groups?))\b",
    re.IGNORECASE,
)


def benchmark_intent(question: str) -> bool:
    """Whether a question asks where a building (or the buildings of each property type) sits among similar buildings"""
    return bool(_INTENT.search(question))


def normal(text: str) -> str:
    """A property type as text that compares equal whatever its case and spacing"""
    return " ".join(text.casefold().split())


@dataclass(frozen=True)
class Row:
    """One row of the data: the five percentiles of site EUI (kBtu/ft²/year) of the buildings that match, and how many"""

    type: str
    size: str
    age: str
    percentiles: tuple[float, ...]
    mean: float | None
    sample: str
    year: int | None


@dataclass(frozen=True)
class TypeMatch:
    """The data's name for a property type, and for its category if the type has one"""

    subtype: str | None
    category: str


def sample_floor(text: str) -> int:
    """The fewest buildings that a row's count says (it gives a range, such as 50-99, or at most 5)"""
    digits = re.match(r"[^\d]*([\d,]+)", text or "")
    return 0 if not digits or (text or "").startswith("≤") else int(digits.group(1).replace(",", ""))


def number(text: str) -> float | None:
    return float(text) if text else None


@cache
def table(dataset: str, version: int) -> dict[tuple[str, str, str], Row]:
    """The rows of a dataset for every climate zone and weekly hours, by (type, size band, age band); `version` is its file's time"""
    del version
    name = "building_subtype" if dataset == "subcategory" else "building_type"
    rows = {}
    with SITE_EUI_DATASETS[dataset].open(newline="", encoding="utf-8") as handle:
        for raw in csv.DictReader(handle):
            if raw["climate_zone"] != ALL or raw["weekly_hours"] != ALL:
                continue
            values = [number(raw[field]) for field in PERCENT_FIELDS]
            percentiles = tuple(value for value in values if value is not None)
            if len(percentiles) < len(PERCENT_FIELDS):
                continue
            rows[(normal(raw[name]), raw["gfa"], raw["year_built"])] = Row(
                type=raw[name],
                size=raw["gfa"],
                age=raw["year_built"],
                percentiles=percentiles,
                mean=number(raw["mean"]),
                sample=raw["row_count"],
                year=int(raw["year_reported"]) if raw["year_reported"] else None,
            )
    return rows


def rows_of(dataset: str) -> dict[tuple[str, str, str], Row]:
    return table(dataset, SITE_EUI_DATASETS[dataset].stat().st_mtime_ns)


def size_band(square_feet: float | None) -> str:
    """The data's size band of a floor area in ft², or All if there is none"""
    if square_feet is None or square_feet < SIZE_BANDS[0][0]:
        return ALL
    return SIZE_BANDS[bisect_right([start for start, _ in SIZE_BANDS], square_feet) - 1][1]


def age_band(year: float | None) -> str:
    """The data's age band of a year built, or All if there is none"""
    if year is None or year < 1:
        return ALL
    return AGE_BANDS[bisect_right([start for start, _ in AGE_BANDS], year) - 1][1]


def resolve_type(property_type: str | None) -> TypeMatch | None:
    """The data's property type of a SEED property type, or None if the data has none for it (and never another type's)"""
    if not property_type or not str(property_type).strip():
        return None
    wanted = normal(str(property_type))
    wanted = normal(ALIASES.get(wanted, wanted))
    for subtype, category in CATEGORY_OF.items():
        if normal(subtype) == wanted:
            return TypeMatch(subtype, category)
    for category in set(CATEGORY_OF.values()):
        if normal(category) == wanted:
            return TypeMatch(None, category)
    return None


@dataclass(frozen=True)
class Match:
    """The row that a building is compared with, and what of the building it could not be matched on"""

    row: Row
    level: str  # subcategory or category: whether the row is of the building's own type or of its category
    relaxed: tuple[str, ...]  # of size and age: the ones whose band has no row with enough buildings, which the row has all of


def usable(row: Row) -> bool:
    return sample_floor(row.sample) >= MIN_SAMPLE


def find_row(kind: TypeMatch, size: str = ALL, age: str = ALL) -> Match | None:
    """
    The row of buildings most like these: of the property type if it has enough buildings, else of its category; of the size and
    age when there are enough of those, else of every size, then every age, which is said in `relaxed`. None if there is none.
    """
    levels = [("subcategory", kind.subtype)] if kind.subtype else []
    levels.append(("category", kind.category))
    # size says more about energy use than age does, so a row of the size is kept over one of the age
    wishes = [(size, age), (size, ALL), (ALL, age), (ALL, ALL)]
    for level, name in levels:
        for wished_size, wished_age in dict.fromkeys(wishes):
            row = rows_of(level).get((normal(name), wished_size, wished_age))
            if row is not None and usable(row):
                relaxed = tuple(
                    label for label, wanted, got in (("size", size, wished_size), ("age", age, wished_age)) if wanted != ALL and got == ALL
                )
                return Match(row, level, relaxed)
    return None


class Curve:
    """
    The distribution of site EUI of the buildings of a row, from its five percentiles (SEED has no more of the data): the EUI of
    each percentile is a smooth, rising function of its normal score (Fritsch-Carlson cubic, straight beyond the 5th and 95th
    percentiles), which passes through every percentile exactly. The percentile of a building is read from that, so it is the
    data's. The density that is drawn is that of the function, averaged a little (see `points`), so it is close to the data's
    percentiles but not exactly through them.
    """

    def __init__(self, percentiles: Sequence[float]):
        self.scores = [NormalDist().inv_cdf(percent / 100) for percent in PERCENTS]
        self.values = list(percentiles)
        gaps = [high - low for low, high in zip(self.scores, self.scores[1:], strict=False)]
        steps = [(high - low) / gap for low, high, gap in zip(self.values, self.values[1:], gaps, strict=False)]
        # a slope of a point is the harmonic mean of the steps either side (rising, so never 0), and the end ones their step's
        slopes = [steps[0]]
        for before, after, gap_before, gap_after in zip(steps, steps[1:], gaps, gaps[1:], strict=False):
            weight_before, weight_after = 2 * gap_after + gap_before, gap_after + 2 * gap_before
            slopes.append((weight_before + weight_after) / (weight_before / before + weight_after / after))
        slopes.append(steps[-1])
        self.gaps, self.slopes = gaps, slopes

    def value_at(self, score: float) -> tuple[float, float]:
        """(the EUI at a normal score, and how fast it rises there)"""
        if score <= self.scores[0]:
            return self.values[0] + self.slopes[0] * (score - self.scores[0]), self.slopes[0]
        if score >= self.scores[-1]:
            return self.values[-1] + self.slopes[-1] * (score - self.scores[-1]), self.slopes[-1]
        index = min(bisect_right(self.scores, score) - 1, len(self.gaps) - 1)
        gap = self.gaps[index]
        t = (score - self.scores[index]) / gap
        low, high = self.values[index], self.values[index + 1]
        slope_low, slope_high = self.slopes[index], self.slopes[index + 1]
        value = (
            (2 * t**3 - 3 * t**2 + 1) * low
            + (t**3 - 2 * t**2 + t) * gap * slope_low
            + (-2 * t**3 + 3 * t**2) * high
            + (t**3 - t**2) * gap * slope_high
        )
        rate = (
            (6 * t**2 - 6 * t) * low / gap
            + (3 * t**2 - 4 * t + 1) * slope_low
            + (-6 * t**2 + 6 * t) * high / gap
            + (3 * t**2 - 2 * t) * slope_high
        )
        return value, rate

    def percentile_of(self, value: float) -> float:
        """The percent of the buildings that use less than a value (0 to 100)"""
        low, high = -8.0, 8.0
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if self.value_at(middle)[0] < value else (low, middle)
        return NormalDist().cdf((low + high) / 2) * 100

    def points(self, count: int = CURVE_POINTS) -> list[tuple[float, float]]:
        """
        (EUI, density) along the curve, left to right, from where the EUI is not below zero; the density is of buildings per unit.
        The percentiles of a few hundred buildings are uneven, so the density between them has bumps that the buildings do not
        (a second peak, say): it is averaged over `SMOOTHING` standard deviations of the normal score, which keeps its shape.
        """
        density = NormalDist().pdf
        reach = CURVE_Z + KERNEL_REACH * SMOOTHING
        step = 2 * reach / (FINE_POINTS - 1)
        scores = [-reach + step * index for index in range(FINE_POINTS)]
        raw = []
        for score in scores:
            value, rate = self.value_at(score)
            raw.append((value, density(score) / rate if rate > 0 else 0.0))
        half = int(KERNEL_REACH * SMOOTHING / step)
        weights = [math.exp(-0.5 * (offset * step / SMOOTHING) ** 2) for offset in range(-half, half + 1)]
        points = []
        for index, score in enumerate(scores):
            if abs(score) > CURVE_Z or raw[index][0] < 0:
                continue
            nearby = [
                (weights[offset + half], raw[index + offset][1]) for offset in range(-half, half + 1) if 0 <= index + offset < FINE_POINTS
            ]
            points.append((raw[index][0], sum(weight * value for weight, value in nearby) / sum(weight for weight, _ in nearby)))
        return points[:: max(1, round(len(points) / count))]


def rounded(value: float) -> float:
    """A number for a chart: no more digits than it can use"""
    return float(f"{value:.6g}") if math.isfinite(value) else 0.0
