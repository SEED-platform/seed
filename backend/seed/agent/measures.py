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


@dataclass(frozen=True)
class Measure:
    name: str
    category: str
    uniformat_code: str
    source: str = SOURCE


def candidate_measures(codes: Iterable[str]) -> list[Measure]:
    """De-duplicated EEMs for the codes, in the order of the codes"""
    return [Measure(item["name"], item["category"], item["uniformat_code"]) for item in bsync_measures(codes)]
