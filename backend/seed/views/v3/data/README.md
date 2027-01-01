# Benchmark CSV Sources

This directory contains various file-backed datasets used by SEED, including benchmark datasets served by the SEED v3 benchmark data API.

Benchmark API files:

- `energystar_site_eui_by_category_<year>.csv`
- `energystar_site_eui_by_subcategory_<year>.csv`

There is one of each for 2022, 2023 and 2024, the years the buildings reported.

Provenance:

- Source repository: [SEED-platform/compare-building-data](https://github.com/SEED-platform/compare-building-data)
- Source notebook: [1_pull_data.ipynb](https://github.com/SEED-platform/compare-building-data/blob/main/1_pull_data.ipynb)

Notes:

- These CSVs were copied into SEED for direct API serving without loading them into database tables.
- If the upstream extraction logic changes, regenerate the CSVs from the source notebook and replace the files in this directory.
- The API endpoint that serves these files is under `/api/v3/benchmark_data/site_eui/`.
- That endpoint defaults to `dataset=category`, the most recent `year_reported` and `output_format=json` when those query parameters are omitted.
- To add a year, copy both of its files here, rename the first column of the category file from `building_subtype` to `building_type`, and add the year to `SITE_EUI_YEARS` in `seed/utils/benchmark_data.py`. The most recent year in that list becomes the default.
- Rows with `weekly_hours` of `All` are queried without a weekly hours filter. Many property types (K-12 schools, hotels, multifamily housing and hospitals, among others) do not report weekly hours, so listing every hours range instead leaves them out of those rows and out of the totals for their category.
