"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Candidate energy efficiency measures from the ESTCP TKBL, found by Uniformat code.

The lookup is deterministic and involves no model: it is the catalog the advisor reasons over, and what it lists for the user.
Only BuildingSync EEMs are used, so recommendations come from one consistent source. The catalog is public reference data
shipped with the `tkbl` package, not organization data.
"""

from collections.abc import Iterable
from dataclasses import dataclass

import tkbl

SOURCE = "BuildingSync EEM"


@dataclass(frozen=True)
class Measure:
    name: str
    category: str
    uniformat_code: str
    source: str = SOURCE

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.name.strip().lower())


def measures_for_code(code: str) -> list[Measure]:
    """The EEMs of one Uniformat code; the catalog answers for codes of any level, from "D50" to "D502002" """
    measures = []
    for row in tkbl.bsync_by_uniformat_code(code):
        name = str(row.get("eem_name") or "").strip()
        if name:
            measures.append(Measure(name=name, category=str(row.get("cat_lev1") or "").strip(), uniformat_code=code))
    return measures


def candidate_measures(codes: Iterable[str]) -> list[Measure]:
    """De-duplicated EEMs for the codes, in the order of the codes"""
    seen: set[tuple[str, str]] = set()
    measures: list[Measure] = []
    for code in dict.fromkeys(code.strip() for code in codes if code and code.strip()):
        for measure in measures_for_code(code):
            if measure.key not in seen:
                seen.add(measure.key)
                measures.append(measure)
    return measures
