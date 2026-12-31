"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from pathlib import Path

# The ENERGY STAR Data Explorer site EUI distributions SEED serves (see the README in the directory)
DATA_DIR = Path(__file__).resolve().parent.parent / "views" / "v3" / "data"
SITE_EUI_YEARS = (2022, 2023, 2024)  # the years the buildings reported, each with a file for every dataset
LATEST_SITE_EUI_YEAR = max(SITE_EUI_YEARS)
SITE_EUI_DATASETS_BY_YEAR = {
    year: {dataset: DATA_DIR / f"energystar_site_eui_by_{dataset}_{year}.csv" for dataset in ("category", "subcategory")}
    for year in SITE_EUI_YEARS
}
SITE_EUI_DATASETS = SITE_EUI_DATASETS_BY_YEAR[LATEST_SITE_EUI_YEAR]  # of the most recent year
