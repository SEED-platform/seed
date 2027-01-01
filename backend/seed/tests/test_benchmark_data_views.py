"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.urls import reverse_lazy

from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.benchmark_data import SITE_EUI_YEARS


class TestBenchmarkDataViews(AccessLevelBaseTestCase):
    def test_site_eui_benchmark_data_json(self):
        url = reverse_lazy("api:v3:benchmark_data-site-eui") + f"?organization_id={self.org.id}&dataset=category&output_format=json"

        response = self.client.get(url, content_type="application/json")

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "success"
        assert body["dataset"] == "category"
        assert body["format"] == "json"
        assert body["count"] > 0
        assert body["data"][0]["building_type"] == "All"
        assert isinstance(body["data"][0]["fifth_percentile"], float)
        assert isinstance(body["data"][0]["median"], float)
        assert isinstance(body["data"][0]["mean"], float)
        assert isinstance(body["data"][0]["year_reported"], int)

    def test_site_eui_benchmark_data_json_uses_null_for_blank_numeric_fields(self):
        url = reverse_lazy("api:v3:benchmark_data-site-eui") + f"?organization_id={self.org.id}&dataset=category&output_format=json"

        response = self.client.get(url, content_type="application/json")

        assert response.status_code == 200
        rows = response.json()["data"]
        row_with_blanks = next(
            row
            for row in rows
            if all(
                row[field] is None
                for field in (
                    "fifth_percentile",
                    "twenty_fifth_percentile",
                    "median",
                    "mean",
                    "seventy_fifth_percentile",
                    "ninety_fifth_percentile",
                )
            )
        )
        assert row_with_blanks["fifth_percentile"] is None
        assert row_with_blanks["twenty_fifth_percentile"] is None
        assert row_with_blanks["median"] is None
        assert row_with_blanks["mean"] is None
        assert row_with_blanks["seventy_fifth_percentile"] is None
        assert row_with_blanks["ninety_fifth_percentile"] is None
        assert isinstance(row_with_blanks["year_reported"], int)

    def test_site_eui_benchmark_data_csv(self):
        url = reverse_lazy("api:v3:benchmark_data-site-eui") + f"?organization_id={self.org.id}&dataset=subcategory&output_format=csv"

        response = self.client.get(url, content_type="application/json")

        assert response.status_code == 200
        assert response["Content-Type"].startswith("text/csv")
        assert "building_subtype,climate_zone" in response.content.decode("utf-8")

    def test_site_eui_benchmark_data_rejects_invalid_dataset(self):
        url = reverse_lazy("api:v3:benchmark_data-site-eui") + f"?organization_id={self.org.id}&dataset=foo&output_format=json"

        response = self.client.get(url, content_type="application/json")

        assert response.status_code == 400
        body = response.json()
        assert body["status"] == "error"
        assert "Invalid dataset" in body["message"]

    def site_eui(self, **params):
        return self.client.get(reverse_lazy("api:v3:benchmark_data-site-eui"), {"organization_id": self.org.id, **params})

    def test_site_eui_benchmark_data_of_each_year(self):
        for dataset, field in (("category", "building_type"), ("subcategory", "building_subtype")):
            for year in SITE_EUI_YEARS:
                with self.subTest(dataset=dataset, year=year):
                    body = self.site_eui(dataset=dataset, year_reported=year).json()

                    assert body["year_reported"] == year
                    assert body["available_years"] == [2022, 2023, 2024]
                    assert {row["year_reported"] for row in body["data"]} == {year}
                    assert all(row[field] for row in body["data"])

    def test_site_eui_benchmark_data_defaults_to_the_most_recent_year(self):
        assert self.site_eui().json()["year_reported"] == 2024

        response = self.site_eui(output_format="csv")
        assert "energystar_site_eui_by_category_2024.csv" in response["Content-Disposition"]

    def test_site_eui_benchmark_data_csv_of_a_year(self):
        response = self.site_eui(output_format="csv", year_reported=2022)

        assert response.status_code == 200
        assert "energystar_site_eui_by_category_2022.csv" in response["Content-Disposition"]
        assert ",2022," in response.content.decode("utf-8").splitlines()[1]

    def test_site_eui_benchmark_data_rejects_a_year_it_does_not_have(self):
        for year in ("2021", "latest", "", "2023.0"):
            with self.subTest(year=year):
                response = self.site_eui(year_reported=year)

                assert response.status_code == 400
                assert response.json()["message"] == "Invalid year_reported. Expected one of: 2022, 2023, 2024"

    def test_site_eui_benchmark_data_has_the_types_without_weekly_hours(self):
        # Portfolio Manager does not ask every type for weekly operating hours, so the rows for all hours must not be filtered by them
        for dataset, field, names in (
            ("category", "building_type", ("Education", "Lodging/residential", "Healthcare")),
            ("subcategory", "building_subtype", ("K-12 School", "Hotel", "Multifamily Housing", "Hospital (General Medical & Surgical)")),
        ):
            url = reverse_lazy("api:v3:benchmark_data-site-eui") + f"?organization_id={self.org.id}&dataset={dataset}&output_format=json"
            rows = {
                row[field]: row
                for row in self.client.get(url, content_type="application/json").json()["data"]
                if all(row[key] == "All" for key in ("climate_zone", "year_built", "weekly_hours", "gfa"))
            }

            for name in names:
                with self.subTest(dataset=dataset, name=name):
                    assert rows[name]["median"] is not None
                    # each has thousands of buildings; the counts are ranges, such as 2,500-9,999
                    assert int(rows[name]["row_count"].split("-")[0].replace(",", "")) >= 1000
