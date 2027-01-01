# Benchmark CSV Sources

This directory contains various file-backed datasets used by SEED, including benchmark datasets served by the SEED v3 benchmark data API.

Benchmark API files:

- `energystar_site_eui_by_category.csv`
- `energystar_site_eui_by_subcategory.csv`

Provenance:

- Source repository: [SEED-platform/compare-building-data](https://github.com/SEED-platform/compare-building-data)
- Source notebook: [1_pull_data.ipynb](https://github.com/SEED-platform/compare-building-data/blob/main/1_pull_data.ipynb)

Notes:

- These CSVs were copied into SEED for direct API serving without loading them into database tables.
- If the upstream extraction logic changes, regenerate the CSVs from the source notebook and replace the files in this directory.
- The API endpoint that serves these files is under `/api/v3/benchmark_data/site_eui/`.
- That endpoint defaults to `dataset=category` and `output_format=json` when those query parameters are omitted.
- The SEED Agent reads the same files (`seed/agent/benchmarks.py`) to place a building, or the buildings of each property type, among the distribution of their type. It maps each data type to its category in `CATEGORY_OF`, which a test checks against these files: if a regenerated file adds or renames a property type, that test fails until `CATEGORY_OF` is updated.
- Rows with `weekly_hours` of `All` are queried without a weekly hours filter. Many property types (K-12 schools, hotels, multifamily housing and hospitals, among others) do not report weekly hours, so listing every hours range instead leaves them out of those rows and out of the totals for their category.
