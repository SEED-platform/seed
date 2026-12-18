"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import re
from datetime import UTC, date, datetime
from io import BytesIO
from unittest import mock

from django.urls import reverse
from openpyxl import load_workbook

from seed.data_importer.models import ImportFile, ImportRecord
from seed.data_importer.tasks import geocode_and_match_buildings_task
from seed.landing.models import SEEDUser as User
from seed.lib.mcm.reader import ROW_DELIMITER
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.models import Organization
from seed.models import ASSESSED_RAW, DATA_STATE_MAPPING, Column, Cycle, FilterGroup, PropertyView
from seed.models import StatusLabel as Label
from seed.test_helpers.fake import (
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
    FakeTaxLotStateFactory,
)
from seed.tests.util import AccessLevelBaseTestCase, DataMappingBaseTestCase
from seed.utils.cache import get_cache_raw
from seed.utils.organizations import create_organization


class TestOrganizationViews(DataMappingBaseTestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        user = User.objects.create_superuser(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(user)

        self.client.login(**user_details)

    def test_matching_criteria_columns_view(self):
        url = reverse("api:v3:organizations-matching-criteria-columns", args=[self.org.id])
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)

        default_matching_criteria_display_names = {
            "PropertyState": [
                "custom_id_1",
                "pm_property_id",
            ],
            "TaxLotState": [
                "custom_id_1",
                "jurisdiction_tax_lot_id",
            ],
        }

        self.assertCountEqual(result["PropertyState"], default_matching_criteria_display_names["PropertyState"])
        self.assertCountEqual(result["TaxLotState"], default_matching_criteria_display_names["TaxLotState"])

    def test_matching_criteria_columns_view_with_nondefault_geocoding_columns(self):
        # Deactivate city for properties and state for taxlots
        self.org.column_set.filter(column_name="city", table_name="PropertyState").update(geocoding_order=0)
        self.org.column_set.filter(column_name="state", table_name="TaxLotState").update(geocoding_order=0)

        # Create geocoding-enabled ED_city for properties and ED_state for taxlots
        self.org.column_set.create(column_name="ed_city", is_extra_data=True, table_name="PropertyState", geocoding_order=3)
        self.org.column_set.create(column_name="ed_state", is_extra_data=True, table_name="TaxLotState", geocoding_order=4)

        url = reverse("api:v3:organizations-geocoding-columns", args=[self.org.id])
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)

        default_matching_criteria_display_names = {
            "PropertyState": [
                "address_line_1",
                "address_line_2",
                "ed_city",
                "state",
                "postal_code",
            ],
            "TaxLotState": [
                "address_line_1",
                "address_line_2",
                "city",
                "ed_state",
                "postal_code",
            ],
        }

        # Specifically use assertEqual as order does matter
        self.assertEqual(result["PropertyState"], default_matching_criteria_display_names["PropertyState"])
        self.assertEqual(result["TaxLotState"], default_matching_criteria_display_names["TaxLotState"])


class TestOrganizationPermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.import_record = ImportRecord.objects.create(
            owner=self.root_owner_user,
            super_organization=self.org,
            access_level_instance=self.org.root,
        )
        self.import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type="Assessed Raw",
            mapping_done=True,
            cached_first_row=ROW_DELIMITER.join(["name", "address", "year built", "building id"]),
        )

        self.property = self.property_factory.get_property()
        self.property_view = self.property_view_factory.get_property_view(prprty=self.property, cycle=Cycle.objects.first())

    def test_column_mappings(self):
        url = reverse("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}"
        params = json.dumps({"mappings": []})

        # child user cannot
        self.login_as_child_member()
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 404

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, params, content_type="application/json")
        assert response.status_code == 200

    def test_column_mappings_creates_new_column(self):
        self.import_record.access_level_instance = self.child_level_instance
        self.import_record.save()
        url = reverse("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}"
        params = json.dumps(
            {
                "mappings": [
                    {
                        "from_field": "a new col",
                        "from_units": None,
                        "to_field": "a new col",
                        "to_field_display_name": "a new col",
                        "to_table_name": "PropertyState",
                    }
                ]
            }
        )

        # child user cannot
        self.login_as_child_member()
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 200
        assert resp.json() == {"status": "error", "message": "user does not have permission to create column a new col"}

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, params, content_type="application/json")
        assert response.status_code == 200
        assert response.json() == {"status": "success"}

    def test_column_mappings_superuser_outside_organization(self):
        superuser_details = {"username": "other_superuser@demo.com", "password": "test_pass", "email": "other_superuser@demo.com"}
        User.objects.create_superuser(**superuser_details)
        url = reverse("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}"
        params = json.dumps(
            {
                "mappings": [
                    {
                        "from_field": "a new col",
                        "from_units": None,
                        "to_field": "a new col",
                        "to_field_display_name": "a new col",
                        "to_table_name": "PropertyState",
                    }
                ]
            }
        )

        # superusers act at the organization's root, as in has_perm, even when they are not members
        self.client.login(**superuser_details)
        response = self.client.post(url, params, content_type="application/json")
        assert response.status_code == 200
        assert response.json() == {"status": "success"}
        assert Column.objects.filter(organization=self.org, table_name="PropertyState", column_name="a new col").exists()

    def test_columns_delete(self):
        url = reverse("api:v3:organizations-columns", args=[self.org.pk])

        # child user cannot
        self.login_as_child_member()
        resp = self.client.delete(url, content_type="application/json")
        assert resp.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 200

    def test_report(self):
        url = reverse("api:v3:organizations-report", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={Cycle.objects.first().id}"

        # child user cannot
        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 0

        # root users can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 1

        # root users can choose
        self.login_as_root_member()
        resp = self.client.get(url + "&access_level_instance_id=" + str(self.child_level_instance.pk), content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 0

        # child user cannot choose
        self.login_as_child_member()
        resp = self.client.get(url + "&access_level_instance_id=" + str(self.root_level_instance.pk), content_type="application/json")
        assert resp.status_code == 400

    def test_report_aggregated(self):
        url = reverse("api:v3:organizations-report-aggregated", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={Cycle.objects.first().id}"

        # child user cannot
        self.login_as_child_member()
        resp = self.client.get(url + "&access_level_instance_id=" + str(self.child_level_instance.pk), content_type="application/json")
        assert resp.json()["aggregated_data"]["property_counts"][0]["num_properties"] == 0

        # root users can
        self.login_as_root_member()
        resp = self.client.get(url + "&access_level_instance_id=" + str(self.root_level_instance.pk), content_type="application/json")
        assert resp.json()["aggregated_data"]["property_counts"][0]["num_properties"] == 1

    def test_report_export(self):
        url = reverse("api:v3:organizations-report-export", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={Cycle.objects.first().id}"
        url += "&x_label=x&y_label=y"

        # child user cannot
        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        assert load_workbook(BytesIO(resp.content)).worksheets[0].cell(2, 3).value == 0

        # root users can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        assert load_workbook(BytesIO(resp.content)).worksheets[0].cell(2, 3).value == 1

    def test_reports_exclude_other_organization_cycles(self):
        other_org, _, _ = create_organization(self.root_owner_user, "other org")
        other_cycle = FakeCycleFactory(organization=other_org, user=self.root_owner_user).get_cycle(name="Other Org Cycle")
        params = f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={other_cycle.id}"
        self.login_as_root_member()

        url = reverse("api:v3:organizations-report", args=[self.org.pk]) + params
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 200
        assert resp.json()["data"]["property_counts"] == []
        assert resp.json()["data"]["axis_data"] == {}

        url = reverse("api:v3:organizations-report-aggregated", args=[self.org.pk]) + params
        resp = self.client.get(url + f"&access_level_instance_id={self.root_level_instance.pk}", content_type="application/json")
        assert resp.status_code == 200
        assert resp.json()["aggregated_data"]["property_counts"] == []

    def test_report_filter_group_is_scoped(self):
        filter_group = FilterGroup.objects.create(name="all", organization_id=self.org.id, inventory_type=0)
        url = reverse("api:v3:organizations-report", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={Cycle.objects.first().id}"

        # a filter group does not widen the child user's (empty) access level instance to the whole organization
        self.login_as_child_member()
        resp = self.client.get(url + f"&filter_group_id={filter_group.id}", content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 0

        # root users still get the filtered properties
        self.login_as_root_member()
        resp = self.client.get(url + f"&filter_group_id={filter_group.id}", content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 1

        # other organizations' filter groups (and missing ones) are not found
        other_org, _, _ = create_organization(self.root_owner_user, "other org")
        other_filter_group = FilterGroup.objects.create(name="all", organization_id=other_org.id, inventory_type=0)
        for filter_group_id in [other_filter_group.id, other_filter_group.id + 1]:
            resp = self.client.get(url + f"&filter_group_id={filter_group_id}", content_type="application/json")
            assert resp.status_code == 404

    def test_reports_missing_params(self):
        self.login_as_root_member()
        params = f"?x_var=building_count&cycle_ids={Cycle.objects.first().id}"

        resp = self.client.get(reverse("api:v3:organizations-report", args=[self.org.pk]) + params, content_type="application/json")
        assert resp.status_code == 400
        assert resp.json() == {"status": "error", "message": "Missing params: y_var"}

        resp = self.client.get(reverse("api:v3:organizations-report-export", args=[self.org.pk]) + params)
        assert resp.status_code == 400
        assert resp.json() == {"status": "error", "message": "Missing params: y_var"}

    def test_sub_org_requires_owner(self):
        url = reverse("api:v3:organizations-sub-org", args=[self.org.pk])
        params = json.dumps({"sub_org_name": "child org", "sub_org_owner_email": self.root_member_user.username})

        # members cannot create sub-organizations (or make themselves owners of existing ones)
        self.login_as_root_member()
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 403
        assert not Organization.objects.filter(name="child org").exists()

        # owners can
        self.login_as_root_owner()
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 200
        assert Organization.objects.get(pk=resp.json()["organization_id"]).parent_org == self.org

    def test_whole_org_match_merge_link_requires_root_member_access(self):
        params = json.dumps({"inventory_type": "properties"})
        for url_name in ["api:v3:organizations-match-merge-link", "api:v3:organizations-match-merge-link-preview"]:
            url = reverse(url_name, args=[self.org.pk])

            # child users cannot match, merge, and link (or preview) inventory outside their access level instance
            self.login_as_child_member()
            resp = self.client.post(url, params, content_type="application/json")
            assert resp.status_code == 403

            # root users can
            self.login_as_root_member()
            resp = self.client.post(url, params, content_type="application/json")
            assert resp.status_code == 200

    def test_whole_org_match_merge_link_result_is_scoped(self):
        self.login_as_root_member()
        url = reverse("api:v3:organizations-match-merge-link", args=[self.org.pk])
        resp = self.client.post(url, json.dumps({"inventory_type": "properties"}), content_type="application/json")
        identifier = ProgressData.from_key(resp.json()["progress_key"]).data["unique_id"]
        result_url = reverse("api:v3:organizations-match-merge-link-result", args=[self.org.pk]) + f"?match_merge_link_id={identifier}"

        # child users cannot get the result
        self.login_as_child_member()
        resp = self.client.get(result_url)
        assert resp.status_code == 403

        # root users can
        self.login_as_root_member()
        resp = self.client.get(result_url)
        assert set(resp.json().keys()) == {"PropertyState", "TaxLotState"}

        # the result cannot be retrieved through another organization
        other_org, _, _ = create_organization(self.root_member_user, "other org")
        other_result_url = (
            reverse("api:v3:organizations-match-merge-link-result", args=[other_org.pk]) + f"?match_merge_link_id={identifier}"
        )
        resp = self.client.get(other_result_url)
        assert resp.status_code == 200
        assert resp.json() is None

    def test_whole_org_match_merge_link_ids_are_unguessable(self):
        self.login_as_root_member()
        url = reverse("api:v3:organizations-match-merge-link", args=[self.org.pk])
        identifiers = []
        for _ in range(2):
            resp = self.client.post(url, json.dumps({"inventory_type": "properties"}), content_type="application/json")
            assert resp.status_code == 200
            identifiers.append(ProgressData.from_key(resp.json()["progress_key"]).data["unique_id"])

        # progress keys are not specific to an organization, so each run's ID cannot be guessed (e.g., by another
        # organization's run, which would then share and retag its progress data)
        assert identifiers[0] != identifiers[1]
        for identifier in identifiers:
            assert re.fullmatch(r"[0-9a-f]{32}", identifier)

        # and the (string) ID retrieves the result
        result_url = reverse("api:v3:organizations-match-merge-link-result", args=[self.org.pk])
        resp = self.client.get(result_url, {"match_merge_link_id": identifiers[0]})
        assert resp.status_code == 200
        assert set(resp.json().keys()) == {"PropertyState", "TaxLotState"}

        # which is required
        resp = self.client.get(result_url)
        assert resp.status_code == 400
        assert resp.json() == {"status": "error", "message": "match_merge_link_id is required"}


class TestOrganizationSampleData(AccessLevelBaseTestCase):
    @mock.patch("seed.views.v3.organizations.save_raw_data")
    @mock.patch("seed.views.v3.organizations.geocode_buildings")
    def test_insert_sample_data(self, mock_geocode_buildings, mock_save_raw_data):
        self.cycle_factory.get_cycle()
        url = reverse("api:v3:organizations-insert-sample-data", args=[self.org.pk])

        # only superusers can insert sample data
        self.login_as_root_owner()
        resp = self.client.get(url)
        assert resp.status_code == 403

        self.client.login(**self.superuser_details)
        resp = self.client.get(url)
        assert resp.status_code == 200
        assert resp.json() == {"status": "success"}

        import_record = ImportRecord.objects.get(super_organization=self.org, name="Auto-Populate")
        assert import_record.access_level_instance == self.org.root
        assert ImportFile.objects.filter(import_record=import_record).count() == 2
        assert mock_save_raw_data.call_count == 2


class TestOrganizationViewsWithFilters(AccessLevelBaseTestCase):
    """
    Test DataView model's ability to return property views based on filter groups
    """

    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.superuser = User.objects.create_superuser(**user_details)
        self.org, _, _ = create_organization(self.superuser, "test-organization-a")
        self.client.login(**user_details)
        self.cycle1 = FakeCycleFactory(organization=self.org, user=self.superuser).get_cycle(
            name="Cycle A", end=datetime(2022, 1, 1, tzinfo=UTC)
        )

        self.label1 = Label.objects.create(name="label1", super_organization=self.org, color="red")
        self.label2 = Label.objects.create(name="label2", super_organization=self.org, color="blue")

        # generate columns
        self.site_eui = Column.objects.get(column_name="site_eui")

        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)

        # generate two different types of properties
        self.office1 = self.property_factory.get_property()
        self.office2 = self.property_factory.get_property()

        # generate property states that are either 'Office' or 'Retail' for filter groups
        # generate property views that are attached to a property and a property-state
        self.state10 = self.property_state_factory.get_property_state(property_name="state10", property_type="office", site_eui=0)
        self.state11 = self.property_state_factory.get_property_state(property_name="state11", property_type="office", site_eui=12)

        self.view10 = PropertyView.objects.create(property=self.office1, cycle=self.cycle1, state=self.state10)
        self.view11 = PropertyView.objects.create(property=self.office2, cycle=self.cycle1, state=self.state11)

        site_eui_id = Column.objects.get(table_name="PropertyState", column_name="site_eui").id
        property_type_id = Column.objects.get(table_name="PropertyState", column_name="property_type").id
        self.office_filter_group = FilterGroup.objects.create(
            name="office",
            organization_id=self.org.id,
            inventory_type=0,  # Property
            query_dict={f"property_type_{property_type_id}__exact": "office", f"site_eui_{site_eui_id}__gt": 1},
        )
        self.office_filter_group.save()

    def test_filtered_report(self):
        url = reverse("api:v3:organizations-report", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&cycle_ids={self.cycle1.id}"

        # Unfiltered report
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 2

        url += f"&filter_group_id={self.office_filter_group.id}"
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["data"]["property_counts"][0]["num_properties"] == 1

    def get_report(self, url_name, filter_group):
        url = reverse(f"api:v3:organizations-{url_name}", args=[self.org.pk])
        url += f"?x_var=building_count&y_var=gross_floor_area&x_label=x&y_label=y&cycle_ids={self.cycle1.id}"
        return self.client.get(url + f"&filter_group_id={filter_group.id}&access_level_instance_id={self.org.root.id}")

    def report_counts(self, query_dict, **labels):
        """The number of properties in the report, aggregated report, and report export with a filter group"""
        filter_group = FilterGroup.objects.create(
            name=f"group {FilterGroup.objects.count()}", organization_id=self.org.id, inventory_type=0, query_dict=query_dict
        )
        for field, label_list in labels.items():
            getattr(filter_group, field).set(label_list)

        report = self.get_report("report", filter_group).json()["data"]
        aggregated_report = self.get_report("report-aggregated", filter_group).json()["aggregated_data"]
        export = load_workbook(BytesIO(self.get_report("report-export", filter_group).content))
        return (
            report["property_counts"][0]["num_properties"],
            aggregated_report["property_counts"][0]["num_properties"],
            export.worksheets[0].cell(2, 3).value,
        )

    def test_filtered_reports_with_grid_filters(self):
        site_eui = f"site_eui_{self.site_eui.id}"
        property_type = f"property_type_{Column.objects.get(table_name='PropertyState', column_name='property_type').id}"
        site_eui_over_1 = {site_eui: {"filterType": "number", "type": "greaterThan", "filter": 1}}

        assert self.report_counts(site_eui_over_1) == (1, 1, 1)
        assert self.report_counts({property_type: {"filterType": "text", "type": "equals", "filter": "office"}}) == (2, 2, 2)
        # with filters saved by the legacy UI
        assert self.report_counts({f"{property_type}__exact": "office", **site_eui_over_1}) == (1, 1, 1)

    def test_filtered_reports_count_properties_with_several_or_labels_once(self):
        self.view10.labels.set([self.label1, self.label2])
        self.view11.labels.set([self.label1])

        assert self.report_counts({}, or_labels=[self.label1, self.label2]) == (2, 2, 2)

    def test_filtered_reports_with_invalid_filters(self):
        # A number filter's text that isn't a number
        query_dict = {f"site_eui_{self.site_eui.id}": {"filterType": "number", "type": "equals", "filter": "abc"}}
        filter_group = FilterGroup.objects.create(name="invalid", organization_id=self.org.id, inventory_type=0, query_dict=query_dict)

        for url_name in ["report", "report-aggregated", "report-export"]:
            resp = self.get_report(url_name, filter_group)
            assert resp.status_code == 400
            assert resp.json()["status"] == "error"

    def test_whole_org_match_merge_link_endpoint_properties(self):
        url = reverse("api:v3:organizations-match-merge-link", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties"})
        raw_result = self.client.post(url, post_params, content_type="application/json")

        self.assertEqual(200, raw_result.status_code)

        raw_content = json.loads(raw_result.content)

        identifier = ProgressData.from_key(raw_content["progress_key"]).data["unique_id"]
        result_key = f"org_match_merge_link_result__{self.org.id}__{identifier}"
        summary = get_cache_raw(result_key)

        summary_keys = list(summary.keys())

        self.assertCountEqual(["PropertyState", "TaxLotState"], summary_keys)

        # try to get result using results endpoint
        get_result_url = (
            reverse("api:v3:organizations-match-merge-link-result", args=[self.org.id]) + "?match_merge_link_id=" + str(identifier)
        )

        get_result_raw_response = self.client.get(get_result_url)
        summary = json.loads(get_result_raw_response.content)

        summary_keys = list(summary.keys())

        self.assertCountEqual(["PropertyState", "TaxLotState"], summary_keys)

    def test_whole_org_match_merge_link_endpoint_taxlots(self):
        url = reverse("api:v3:organizations-match-merge-link", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "taxlots"})
        raw_result = self.client.post(url, post_params, content_type="application/json")

        self.assertEqual(200, raw_result.status_code)

        raw_content = json.loads(raw_result.content)

        identifier = ProgressData.from_key(raw_content["progress_key"]).data["unique_id"]
        result_key = f"org_match_merge_link_result__{self.org.id}__{identifier}"
        summary = get_cache_raw(result_key)

        summary_keys = list(summary.keys())

        self.assertCountEqual(["PropertyState", "TaxLotState"], summary_keys)

        # try to get result using results endpoint
        get_result_url = (
            reverse("api:v3:organizations-match-merge-link-result", args=[self.org.id]) + "?match_merge_link_id=" + str(identifier)
        )

        get_result_raw_response = self.client.get(get_result_url)
        summary = json.loads(get_result_raw_response.content)

        summary_keys = list(summary.keys())

        self.assertCountEqual(["PropertyState", "TaxLotState"], summary_keys)


class TestOrganizationPreviewViews(DataMappingBaseTestCase):
    def setUp(self):
        selfvars = self.set_up(ASSESSED_RAW)
        self.user, self.org, self.import_file_1, self.import_record_1, self.cycle_1 = selfvars

        cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.cycle_2 = cycle_factory.get_cycle(name="Cycle 2")
        self.import_record_2, self.import_file_2 = self.create_import_file(self.user, self.org, self.cycle_2)

        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}

        self.client.login(**user_details)

        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        self.taxlot_state_factory = FakeTaxLotStateFactory(organization=self.org)

    def test_whole_org_match_merge_link_preview_endpoint_invalid_columns(self):
        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties", "add": ["DNE col 1"], "remove": ["DNE col 2"]})
        raw_result = self.client.post(url, post_params, content_type="application/json")
        self.assertEqual(404, raw_result.status_code)

    def test_whole_org_match_merge_link_preview_endpoint_rejects_geometry_columns(self):
        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties", "add": ["property_footprint"], "remove": []})
        raw_result = self.client.post(url, post_params, content_type="application/json")
        self.assertEqual(400, raw_result.status_code)
        self.assertEqual("Geometry columns can't be matching criteria", raw_result.json()["message"])

    def test_whole_org_match_merge_link_preview_endpoint_properties(self):
        # Cycle 1 / ImportFile 1 - Create 1 property
        base_property_details = {
            "pm_property_id": "1st Non-Match Set",
            "city": "City 1",
            "property_name": "Match Set",
            "import_file_id": self.import_file_1.id,
            "data_state": DATA_STATE_MAPPING,
            "no_default_data": False,
            "raw_access_level_instance_id": self.org.root.id,
        }
        print(PropertyView.objects.count())
        print()

        ps_1 = self.property_state_factory.get_property_state(**base_property_details)

        self.import_file_1.mapping_done = True
        self.import_file_1.save()
        geocode_and_match_buildings_task(self.import_file_1.id)

        # Cycle 2 / ImportFile 2 - Create 1 unlinked property
        base_property_details["pm_property_id"] = "2nd Non-Match Set"
        base_property_details["property_name"] = "Match Set"
        base_property_details["import_file_id"] = self.import_file_2.id
        ps_2 = self.property_state_factory.get_property_state(**base_property_details)

        self.import_file_2.mapping_done = True
        self.import_file_2.save()
        geocode_and_match_buildings_task(self.import_file_2.id)

        # Check there doesn't exist links
        print(PropertyView.objects.count())
        print(ps_1.propertyview_set.values("id"))
        print(ps_2.propertyview_set.values("id"))
        self.assertNotEqual(ps_1.propertyview_set.first().property_id, ps_2.propertyview_set.first().property_id)

        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties", "add": ["property_name"], "remove": ["pm_property_id"]})
        raw_result = self.client.post(url, post_params, content_type="application/json")

        # Check there *still* doesn't exist links
        self.assertNotEqual(ps_1.propertyview_set.first().property_id, ps_2.propertyview_set.first().property_id)

        self.assertEqual(200, raw_result.status_code)

        raw_content = json.loads(raw_result.content)

        identifier = ProgressData.from_key(raw_content["progress_key"]).data["unique_id"]
        result_key = f"org_match_merge_link_result__{self.org.id}__{identifier}"
        raw_summary = get_cache_raw(result_key)
        summary = {str(k): v for k, v in raw_summary.items() if v}  # ignore empty cycles

        # Check format of summary
        self.assertCountEqual([str(self.cycle_1.id), str(self.cycle_2.id)], summary.keys())

        # Check that preview shows links would be created
        self.assertEqual(summary[str(self.cycle_1.id)][0]["id"], summary[str(self.cycle_2.id)][0]["id"])

        # try to get result using results endpoint
        get_result_url = (
            reverse("api:v3:organizations-match-merge-link-result", args=[self.org.id]) + "?match_merge_link_id=" + str(identifier)
        )

        get_result_raw_response = self.client.get(get_result_url)
        raw_summary = json.loads(get_result_raw_response.content)

        summary = {str(k): v for k, v in raw_summary.items() if v}  # ignore empty cycles

        # Check format of summary
        self.assertCountEqual([str(self.cycle_1.id), str(self.cycle_2.id)], summary.keys())

        # Check that preview shows links would be created
        self.assertEqual(summary[str(self.cycle_1.id)][0]["id"], summary[str(self.cycle_2.id)][0]["id"])

    def test_whole_org_match_merge_link_preview_endpoint_taxlots(self):
        # Cycle 1 / ImportFile 1 - Create 1 taxlot
        base_taxlot_details = {
            "jurisdiction_tax_lot_id": "1st Non-Match Set",
            "city": "City 1",
            "district": "Match Set",
            "import_file_id": self.import_file_1.id,
            "data_state": DATA_STATE_MAPPING,
            "no_default_data": False,
            "raw_access_level_instance_id": self.org.root.id,
        }

        tls_1 = self.taxlot_state_factory.get_taxlot_state(**base_taxlot_details)

        self.import_file_1.mapping_done = True
        self.import_file_1.save()
        geocode_and_match_buildings_task(self.import_file_1.id)

        # Cycle 2 / ImportFile 2 - Create 1 unlinked taxlot
        base_taxlot_details["jurisdiction_tax_lot_id"] = "2nd Non-Match Set"
        base_taxlot_details["district"] = "Match Set"
        base_taxlot_details["import_file_id"] = self.import_file_2.id
        tls_2 = self.taxlot_state_factory.get_taxlot_state(**base_taxlot_details)

        self.import_file_2.mapping_done = True
        self.import_file_2.save()
        geocode_and_match_buildings_task(self.import_file_2.id)

        # Check there doesn't exist links
        self.assertNotEqual(tls_1.taxlotview_set.first().taxlot_id, tls_2.taxlotview_set.first().taxlot_id)

        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "taxlots", "add": ["district"], "remove": ["jurisdiction_tax_lot_id"]})
        raw_result = self.client.post(url, post_params, content_type="application/json")

        # Check there *still* doesn't exist links
        self.assertNotEqual(tls_1.taxlotview_set.first().taxlot_id, tls_2.taxlotview_set.first().taxlot_id)

        self.assertEqual(200, raw_result.status_code)

        raw_content = json.loads(raw_result.content)

        identifier = ProgressData.from_key(raw_content["progress_key"]).data["unique_id"]
        result_key = f"org_match_merge_link_result__{self.org.id}__{identifier}"
        raw_summary = get_cache_raw(result_key)

        summary = {str(k): v for k, v in raw_summary.items() if v}  # ignore empty cycles

        # Check format of summary
        self.assertCountEqual([str(self.cycle_1.id), str(self.cycle_2.id)], summary.keys())

        # Check that preview shows links would be created
        self.assertEqual(summary[str(self.cycle_1.id)][0]["id"], summary[str(self.cycle_2.id)][0]["id"])

        # try to get result using results endpoint
        get_result_url = (
            reverse("api:v3:organizations-match-merge-link-result", args=[self.org.id]) + "?match_merge_link_id=" + str(identifier)
        )

        get_result_raw_response = self.client.get(get_result_url)
        raw_summary = json.loads(get_result_raw_response.content)

        summary = {str(k): v for k, v in raw_summary.items() if v}  # ignore empty cycles

        # Check format of summary
        self.assertCountEqual([str(self.cycle_1.id), str(self.cycle_2.id)], summary.keys())

        # Check that preview shows links would be created
        self.assertEqual(summary[str(self.cycle_1.id)][0]["id"], summary[str(self.cycle_2.id)][0]["id"])

    def test_whole_org_match_merge_link_preview_endpoint_requires_a_column(self):
        # Two views that the organization's matching criteria would merge
        view_factory = FakePropertyViewFactory(organization=self.org, user=self.user, cycle=self.cycle_1)
        views = [view_factory.get_property_view(pm_property_id="12345", custom_id_1="A1") for _ in range(2)]

        # Removing every criterion leaves nothing to preview, rather than running (and committing) a real match-merge-link
        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties", "add": [], "remove": ["pm_property_id", "custom_id_1"]})
        raw_result = self.client.post(url, post_params, content_type="application/json")
        self.assertEqual(400, raw_result.status_code)
        self.assertEqual({"status": "error", "message": "There must be at least one matching criteria column."}, raw_result.json())
        self.assertEqual(2, PropertyView.objects.filter(pk__in=[view.pk for view in views]).count())

    def test_whole_org_match_merge_link_preview_endpoint_caches_dates(self):
        # A preview's summary has dates, which the JSON task serializer can't encode, so the task caches it in the worker
        for import_file, pm_property_id in [(self.import_file_1, "1st Non-Match Set"), (self.import_file_2, "2nd Non-Match Set")]:
            self.property_state_factory.get_property_state(
                pm_property_id=pm_property_id,
                property_name="Match Set",
                year_ending=date(2020, 12, 31),
                import_file_id=import_file.id,
                data_state=DATA_STATE_MAPPING,
                no_default_data=False,
                raw_access_level_instance_id=self.org.root.id,
            )
            import_file.mapping_done = True
            import_file.save()
            geocode_and_match_buildings_task(import_file.id)

        url = reverse("api:v3:organizations-match-merge-link-preview", args=[self.org.id])
        post_params = json.dumps({"inventory_type": "properties", "add": ["property_name"], "remove": ["pm_property_id"]})
        raw_result = self.client.post(url, post_params, content_type="application/json")
        self.assertEqual(200, raw_result.status_code)

        progress_data = ProgressData.from_key(raw_result.json()["progress_key"])
        self.assertEqual("success", progress_data.data["status"])
        identifier = progress_data.data["unique_id"]
        raw_summary = get_cache_raw(f"org_match_merge_link_result__{self.org.id}__{identifier}")
        self.assertIn(date(2020, 12, 31), raw_summary[self.cycle_1.id][0].values())

        result_url = reverse("api:v3:organizations-match-merge-link-result", args=[self.org.id])
        summary = self.client.get(result_url, {"match_merge_link_id": identifier}).json()
        self.assertIn("2020-12-31", summary[str(self.cycle_1.id)][0].values())


class TestOrganizationCreateValidation(AccessLevelBaseTestCase):
    def test_create_requires_organization_name(self):
        url = reverse("api:v3:organizations-list")
        self.login_as_root_member()
        own_id = self.root_member_user.id
        for body, message in [
            ({"user_id": own_id}, "organization_name: This field is required."),
            ({"user_id": own_id, "organization_name": ""}, "organization_name: This field may not be blank."),
            ({"user_id": own_id, "organization_name": "x" * 101}, "organization_name: Ensure this field has no more than 100 characters."),
            ({"organization_name": "New Org"}, "user_id: This field is required."),
            ([own_id, "New Org"], "Invalid data. Expected a dictionary, but got list."),
        ]:
            resp = self.client.post(url, json.dumps(body), content_type="application/json")
            self.assertEqual(400, resp.status_code, body)
            self.assertEqual({"status": "error", "message": message}, resp.json())
        self.assertFalse(Organization.objects.filter(users=self.root_member_user).exclude(pk=self.org.pk).exists())

        # Users still can't create organizations for others
        resp = self.client.post(
            url, json.dumps({"user_id": self.superuser.id, "organization_name": "New Org"}), content_type="application/json"
        )
        self.assertEqual(403, resp.status_code)

        resp = self.client.post(url, json.dumps({"user_id": str(own_id), "organization_name": "New Org"}), content_type="application/json")
        self.assertEqual(200, resp.status_code)
        self.assertEqual("New Org", Organization.objects.get(pk=resp.json()["organization"]["id"]).name)

    def test_create_requires_integer_user_id_for_superusers(self):
        url = reverse("api:v3:organizations-list")
        for body, message in [
            ({"organization_name": "New Org"}, "user_id: This field is required."),
            ({"user_id": "abc", "organization_name": "New Org"}, "user_id: A valid integer is required."),
        ]:
            resp = self.client.post(url, json.dumps(body), content_type="application/json")
            self.assertEqual(400, resp.status_code, body)
            self.assertEqual({"status": "error", "message": message}, resp.json())
        self.assertFalse(Organization.objects.filter(name="New Org").exists())


class TestSubOrganizationValidation(AccessLevelBaseTestCase):
    def test_sub_org_requires_name_and_owner_email(self):
        url = reverse("api:v3:organizations-sub-org", args=[self.org.pk])
        email = self.root_member_user.username
        self.login_as_root_owner()
        for body, message in [
            ({"sub_org_owner_email": email}, "sub_org_name: This field is required."),
            ({"sub_org_name": "child org"}, "sub_org_owner_email: This field is required."),
            ({"sub_org_name": "child org", "sub_org_owner_email": [email]}, "sub_org_owner_email: Not a valid string."),
            ({"sub_org_name": "x" * 101, "sub_org_owner_email": email}, "sub_org_name: Ensure this field has no more than 100 characters."),
        ]:
            resp = self.client.post(url, json.dumps(body), content_type="application/json")
            self.assertEqual(400, resp.status_code, body)
            self.assertEqual({"status": "error", "message": message}, resp.json())
        self.assertFalse(Organization.objects.filter(parent_org=self.org).exists())
