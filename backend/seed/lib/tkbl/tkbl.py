"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from collections.abc import Iterable

from tkbl import bsync_by_uniformat_code

EISA432_CODES = {
    "A101090",
    "B101090",
    "B201003",
    "B201005",
    "B201011",
    "B202001",
    "B202004",
    "B301003",
    "C303090",
    "D101090",
    "D201001",
    "D202001",
    "D202003",
    "D202005",
    "D202090",
    "D301005",
    "D301006",
    "D301090",
    "D302001",
    "D302090",
    "D303001",
    "D303002",
    "D303090",
    "D304001",
    "D304002",
    "D304003",
    "D304008",
    "D304090",
    "D305006",
    "D306001",
    "D306002",
    "D306003",
    "D306090",
    "D309002",
    "D309090",
    "D501002",
    "D501006",
    "D501090",
    "D502002",
    "D502090",
    "G205007",
    "G302004",
    "G302090",
    "G306006",
    "G401002",
    "G401003",
    "G401090",
    "G402001",
}

FOSSIL_FUEL_CODES = {
    "D201006",
    "D202003",
    "D301002",
    "D301090",
    "D302001",
    "D302002",
    "D302003",
    "D302004",
    "D302090",
    "D303001",
    "D303002",
    "D303090",
    "D304008",
    "D305001",
    "D305006",
    "D305090",
    "D309002",
    "D309090",
}


def bsync_measures(codes: Iterable[str]) -> list[dict]:
    """
    The BuildingSync EEMs the TKBL lists for the Uniformat codes (of any level, "D50" to "D502002"), in the order of the codes,
    each name of a category once: {"name", "category", "uniformat_code"}, the code being the one asked about
    """
    seen: set[tuple[str, str]] = set()
    measures = []
    for code in dict.fromkeys(code.strip() for code in codes if code and code.strip()):
        for row in bsync_by_uniformat_code(code):
            name, category = str(row.get("eem_name") or "").strip(), str(row.get("cat_lev1") or "").strip()
            if name and (category, name.lower()) not in seen:
                seen.add((category, name.lower()))
                measures.append({"name": name, "category": category, "uniformat_code": code})
    return measures
