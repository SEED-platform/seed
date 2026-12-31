"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from pathlib import Path

# The ENERGY STAR Data Explorer site EUI distributions SEED serves (see the README in the directory)
DATA_DIR = Path(__file__).resolve().parent.parent / "views" / "v3" / "data"
SITE_EUI_DATASETS = {
    "category": DATA_DIR / "energystar_site_eui_by_category.csv",
    "subcategory": DATA_DIR / "energystar_site_eui_by_subcategory.csv",
}
