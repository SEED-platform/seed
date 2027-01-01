"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Candidate energy efficiency measures (BuildingSync EEMs of the ESTCP TKBL) by Uniformat code: public reference data,
looked up without a model.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from seed.lib.tkbl.tkbl import bsync_measures

SOURCE = "BuildingSync EEM"
SYSTEM_CODE_CHARS = 5  # of a Uniformat code, those of its system, e.g., D3020 of D302002


@dataclass(frozen=True)
class Measure:
    name: str
    category: str
    uniformat_code: str
    source: str = SOURCE


def candidate_measures(codes: Iterable[str]) -> list[Measure]:
    """
    De-duplicated EEMs for the codes, in the order of the codes. The catalog has none for most detailed codes ("D302002"), which
    get those of the system they are part of ("D3020").
    """
    measures: dict[tuple[str, str], Measure] = {}
    for code in dict.fromkeys(code.strip() for code in codes if code):
        for item in bsync_measures([code]) or bsync_measures([code[:SYSTEM_CODE_CHARS]]):
            measures.setdefault((item["category"], item["name"].lower()), Measure(item["name"], item["category"], code))
    return list(measures.values())
