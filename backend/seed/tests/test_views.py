"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import datetime
from unittest import mock

from django.test import TestCase
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from seed.data_importer.models import ImportFile, ImportRecord
from seed.landing.models import SEEDUser as User
from seed.lib.mcm.reader import ROW_DELIMITER
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.models import ROLE_MEMBER, ROLE_OWNER, ROLE_VIEWER, Organization, OrganizationUser
from seed.models import VIEW_LIST_TAXLOT, Column, ColumnMapping, PropertyView, StatusLabel, TaxLot, TaxLotProperty, TaxLotView, Unit
from seed.test_helpers.fake import (
    FakeColumnFactory,
    FakeColumnListProfileFactory,
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakeTaxLotFactory,
    FakeTaxLotStateFactory,
)
from seed.tests.util import AccessLevelBaseTestCase, AssertDictSubsetMixin, DeleteModelsTestCase
from seed.utils.cache import delete_cache, get_cache, set_cache_raw
from seed.utils.organizations import create_organization

DEFAULT_CUSTOM_COLUMNS = [
    "project_id",
    "project_building_snapshots__status_label__name",
    "address_line_1",
    "city",
    "state_province",
]


COLUMNS_TO_SEND = [
    *DEFAULT_CUSTOM_COLUMNS,
    "postal_code",
    "pm_parent_property_id",
    # 'calculated_taxlot_ids', 'primary',
    "extra_data_field",
    "jurisdiction_tax_lot_id",
    "is secret lair",
    "paint color",
    "number of secret gadgets",
]


class MainViewTests(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**user_details)

    def test_home(self):
        response = self.client.get(reverse("seed:home"))
        self.assertEqual(200, response.status_code)

    def test_documentation_anonymous(self):
        self.client.logout()
        response = self.client.get(reverse("docs:documentation"))
        self.assertEqual(200, response.status_code)


class GetDatasetsViewsTests(TestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**user_details)

    def test_get_datasets(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()
        response = self.client.get(reverse("api:v3:datasets-list"), {"organization_id": self.org.pk})
        self.assertEqual(1, len(response.json()["datasets"]))

    def test_get_datasets_count(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()
        response = self.client.get(reverse("api:v3:datasets-count"), {"organization_id": self.org.pk})
        self.assertEqual(200, response.status_code)
        j = response.json()
        self.assertEqual(j["status"], "success")
        self.assertEqual(j["datasets_count"], 1)

    def test_get_datasets_count_invalid(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()
        response = self.client.get(reverse("api:v3:datasets-count"), {"organization_id": 6666})
        self.assertEqual(403, response.status_code)
        j = response.json()
        self.assertEqual(j["status"], "error")
        self.assertEqual(j["message"], "Organization does not exist")

    def test_get_dataset(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()
        response = self.client.get(reverse("api:v3:datasets-detail", args=[import_record.pk]) + "?organization_id=" + str(self.org.pk))
        self.assertEqual("success", response.json()["status"])

    def test_delete_dataset(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()

        response = self.client.delete(
            reverse_lazy("api:v3:datasets-detail", args=[import_record.pk]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        self.assertEqual("success", response.json()["status"])
        self.assertFalse(ImportRecord.objects.filter(pk=import_record.pk).exists())

    def test_update_dataset(self):
        import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        import_record.super_organization = self.org
        import_record.save()

        post_data = {"dataset": "new"}

        response = self.client.put(
            reverse_lazy("api:v3:datasets-detail", args=[import_record.pk]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
            data=json.dumps(post_data),
        )
        self.assertEqual("success", response.json()["status"])
        self.assertTrue(ImportRecord.objects.filter(pk=import_record.pk, name="new").exists())

    def test_create_and_update_dataset_require_a_name(self):
        import_record = ImportRecord.objects.create(
            owner=self.user, access_level_instance=self.org.root, super_organization=self.org, name="old"
        )
        org_params = f"?organization_id={self.org.pk}"
        create_url = reverse_lazy("api:v3:datasets-list") + org_params
        update_url = reverse_lazy("api:v3:datasets-detail", args=[import_record.pk]) + org_params
        bad_names = [None, "", "   ", 5, "x" * 256]

        for body in [{}, ["name"], *({"name": name} for name in bad_names)]:
            with self.subTest(body=body):
                response = self.client.post(create_url, data=json.dumps(body), content_type="application/json")
                self.assertEqual(400, response.status_code)
                self.assertEqual("error", response.json()["status"])
        self.assertEqual(1, ImportRecord.objects.filter(super_organization=self.org).count())

        for body in [{}, ["dataset"], *({"dataset": name} for name in bad_names)]:
            with self.subTest(body=body):
                response = self.client.put(update_url, data=json.dumps(body), content_type="application/json")
                self.assertEqual(400, response.status_code)
                self.assertEqual("error", response.json()["status"])
        import_record.refresh_from_db()
        self.assertEqual("old", import_record.name)


class DatasetPermissionsTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.root_import_record = ImportRecord.objects.create(
            super_organization=self.org, owner=self.root_owner_user, access_level_instance=self.root_level_instance
        )
        self.child_import_record = ImportRecord.objects.create(
            super_organization=self.org, owner=self.root_owner_user, access_level_instance=self.child_level_instance
        )

    def test_dataset_list(self):
        url = reverse_lazy("api:v3:datasets-list") + f"?organization_id={self.org.id}"

        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert len(resp.json()["datasets"]) == 1

        # root member can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert len(resp.json()["datasets"]) == 2

    def test_dataset_update(self):
        url = reverse_lazy("api:v3:datasets-detail", args=[self.root_import_record.pk]) + f"?organization_id={self.org.id}"
        params = json.dumps({"dataset": "new name"})

        self.login_as_child_member()
        resp = self.client.put(url, params, content_type="application/json")
        assert resp.status_code == 404

        # root member can
        self.login_as_root_member()
        resp = self.client.put(url, params, content_type="application/json")
        assert resp.status_code == 200

    def test_dataset_retrieve(self):
        url = reverse_lazy("api:v3:datasets-detail", args=[self.root_import_record.pk]) + f"?organization_id={self.org.id}"

        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 404

        # root member can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 200

    def test_dataset_destroy(self):
        url = reverse_lazy("api:v3:datasets-detail", args=[self.root_import_record.pk]) + f"?organization_id={self.org.id}"

        self.login_as_child_member()
        resp = self.client.delete(url, content_type="application/json")
        assert resp.status_code == 404

        # root member can
        self.login_as_root_member()
        resp = self.client.delete(url, content_type="application/json")
        assert resp.status_code == 200

    def test_dataset_create(self):
        url = reverse_lazy("api:v3:datasets-list") + f"?organization_id={self.org.id}"
        params = json.dumps({"name": "hi"})

        self.login_as_child_member()
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 200
        assert self.child_level_instance.id == ImportRecord.objects.get(pk=resp.json()["id"]).access_level_instance_id

        # root member can
        self.login_as_root_member()
        params = json.dumps({"name": "hoi"})
        resp = self.client.post(url, params, content_type="application/json")
        assert resp.status_code == 200
        assert self.root_level_instance.id == ImportRecord.objects.get(pk=resp.json()["id"]).access_level_instance_id

    def test_dataset_count(self):
        url = reverse_lazy("api:v3:datasets-count") + f"?organization_id={self.org.id}"

        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["datasets_count"] == 1

        # root member can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.json()["datasets_count"] == 2


class ImportFileViewsTests(TestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2016, 1, 1, tzinfo=timezone.get_current_timezone()))

        self.import_record = ImportRecord.objects.create(owner=self.user, super_organization=self.org, access_level_instance=self.org.root)
        self.import_file = ImportFile.objects.create(
            import_record=self.import_record, cycle=self.cycle, cached_first_row="Name|#*#|Address"
        )

        self.client.login(**user_details)

    def test_get_import_file(self):
        response = self.client.get(
            reverse("api:v3:import_files-detail", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)
        )
        self.assertEqual(self.import_file.pk, response.json()["import_file"]["id"])

    def test_delete_file(self):
        url = reverse("api:v3:import_files-detail", args=[self.import_file.pk])
        response = self.client.delete(
            url + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        self.assertEqual("success", response.json()["status"])
        self.assertFalse(ImportFile.objects.filter(pk=self.import_file.pk).exists())

    def test_get_matching_and_geocoding_results(self):
        response = self.client.get(
            "/api/v3/import_files/" + str(self.import_file.pk) + "/matching_and_geocoding_results/?organization_id=" + str(self.org.pk)
        )
        self.assertEqual("success", response.json()["status"])


class TestMCMViews(TestCase):
    expected_mappings = {
        "address": ["owner_address", 70],
        "building id": ["Building air leakage", 64],
        "name": ["Name of Audit Certification Holder", 47],
        "year built": ["year_built", 50],
    }

    raw_columns_expected = {"status": "success", "raw_columns": ["name", "address", "year built", "building id"]}

    def assert_expected_mappings(self, actual, expected):
        """
        For each k,v pair of form column_name: [dest_col, confidence]
        in actual, assert that expected contains the same column_name
        and dest_col mapping.
        """
        # fields returned by mapping will change depending on the
        # BEDES columns in the database; confidence will also change
        # depending on the columns in the db and the mapper implementation
        for orig_col in actual:
            expected_dest, _expected_confidence = expected[orig_col]
            dest_col, _suggested_confidence = actual[orig_col]

            # don't assert confidence matches since the implementation
            # is changing and it depends on the mappings in the system
            self.assertEqual(dest_col, expected_dest)

    def setUp(self):
        self.maxDiff = None
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)

        self.client.login(**user_details)
        self.import_record = ImportRecord.objects.create(owner=self.user, access_level_instance=self.org.root)
        self.import_record.super_organization = self.org
        self.import_record.save()
        self.import_file = ImportFile.objects.create(
            import_record=self.import_record, cached_first_row=ROW_DELIMITER.join(["name", "address", "year built", "building id"])
        )

    def test_get_column_mapping_suggestions(self):
        response = self.client.get(
            reverse_lazy("api:v3:import_files-mapping-suggestions", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        self.assertEqual("success", response.json()["status"])

    def test_get_column_mapping_suggestions_pm_file(self):
        response = self.client.get(
            reverse_lazy("api:v3:import_files-mapping-suggestions", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        self.assertEqual("success", response.json()["status"])

    def test_get_column_mapping_suggestions_with_columns(self):
        # create some mappings to model columns in the org
        # in order to test that model columns are always
        # only returned as the first 37 building_columns
        raw_col = Column.objects.create(organization=self.org, column_name="address")
        model_col = Column.objects.create(organization=self.org, column_name="address_line_1")
        mapping = ColumnMapping.objects.create(super_organization=self.org)
        mapping.column_raw.add(raw_col)
        mapping.column_mapped.add(model_col)
        mapping.save()

        response = self.client.get(
            reverse_lazy("api:v3:import_files-mapping-suggestions", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        self.assertEqual("success", response.json()["status"])

    def test_get_raw_column_names(self):
        """Good case for ``get_raw_column_names``."""
        resp = self.client.get(
            reverse_lazy("api:v3:import_files-raw-column-names", args=[self.import_file.id]) + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )

        body = resp.json()
        self.assertDictEqual(body, self.raw_columns_expected)

    def test_save_column_mappings(self):
        self.assertEqual(ColumnMapping.objects.filter(super_organization=self.org).count(), 0)

        # create a National Median Site Energy use
        float_unit = Unit.objects.create(unit_name="test energy use intensity", unit_type=Unit.FLOAT)
        Column.objects.create(
            organization=self.org,
            table_name="PropertyState",
            column_name="Global National Median Site Energy Use",
            unit=float_unit,
            is_extra_data=True,
        )

        resp = self.client.post(
            reverse_lazy("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}",
            data=json.dumps(
                {
                    "mappings": [
                        {
                            "from_field": "eui",
                            "to_field": "site_eui",
                            "to_table_name": "PropertyState",
                        },
                        {
                            "from_field": "National Median Site EUI (kBtu/ft2)",
                            "to_field": "Global National Median Site Energy Use",
                            "to_table_name": "PropertyState",
                        },
                    ]
                }
            ),
            content_type="application/json",
        )

        self.assertDictEqual(resp.json(), {"status": "success"})

        # test mapping a column that already has a global definition
        # should create a new column for that org with the same data
        # as the global definition
        # NL: There is not a global definition in the test cases, so we created one above.
        energy_use_columns = Column.objects.filter(organization=self.org, column_name="Global National Median Site Energy Use")

        self.assertEqual(len(energy_use_columns), 1)

        eu_col = energy_use_columns.first()
        self.assertTrue(eu_col.unit is not None)
        self.assertEqual(eu_col.unit.unit_name, "test energy use intensity")
        self.assertEqual(eu_col.unit.unit_type, Unit.FLOAT)

    def test_save_column_mappings_idempotent(self):
        """We need to make successive calls to save_column_mappings."""
        # Save the first mapping, just like before
        self.assertEqual(ColumnMapping.objects.filter(super_organization=self.org).count(), 0)
        resp = self.client.post(
            reverse_lazy("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}",
            data=json.dumps(
                {
                    "mappings": [
                        {
                            "from_field": "eui",
                            "to_field": "site_eui",
                            "to_table_name": "PropertyState",
                        },
                    ]
                }
            ),
            content_type="application/json",
        )
        self.assertDictEqual(resp.json(), {"status": "success"})
        self.assertEqual(ColumnMapping.objects.filter(super_organization=self.org).count(), 1)

        # the second user in the org makes the same save, which should not be
        # unique
        user_2_details = {
            "username": "test_2_user@demo.com",
            "password": "test_pass",
            "email": "test_2_user@demo.com",
        }
        user_2 = User.objects.create_user(**user_2_details)
        OrganizationUser.objects.create(user=user_2, organization=self.org, access_level_instance=self.org.root)
        self.client.login(**user_2_details)

        self.client.post(
            reverse_lazy("api:v3:organizations-column-mappings", args=[self.org.pk]) + f"?import_file_id={self.import_file.id}",
            data=json.dumps(
                {
                    "import_file_id": self.import_file.id,
                    "mappings": [
                        {
                            "from_field": "eui",
                            "to_field": "site_eui",
                            "to_table_name": "PropertyState",
                        },
                    ],
                }
            ),
            content_type="application/json",
        )

        # Sure enough, we haven't created a new ColumnMapping
        self.assertDictEqual(resp.json(), {"status": "success"})
        self.assertEqual(ColumnMapping.objects.filter(super_organization=self.org).count(), 1)

    def test_progress(self):
        """Make sure we retrieve data from cache properly."""
        progress_data = ProgressData(
            func_name="fun_func", unique_id=23, organization_id=self.org.id, access_level_instance_id=self.org.root.id
        )
        progress_data.total = 2
        progress_data.save()
        progress_data.step("Some Status Message")  # bump to 50%

        resp = self.client.get(reverse("api:v3:progress-detail", args=[progress_data.key]), content_type="application/json")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body.get("progress", None), 50)
        self.assertEqual(body.get("status_message", None), progress_data.data["status_message"])

    def test_progress_only_reads_progress_keys(self):
        """Other cache entries, e.g., mapping results, cannot be read as progress"""
        unique_id = f"{self.org.id}12345"
        set_cache_raw(unique_id, {"status": "success", "properties": [{"address_line_1": "123 Main St"}]})

        resp = self.client.get(reverse("api:v3:progress-detail", args=[unique_id]), content_type="application/json")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"progress_key": unique_id, "progress": 0, "status": "waiting"})

    def test_create_dataset(self):
        """tests the create_dataset view, allows duplicate dataset names"""
        DATASET_NAME_1 = "test_name 1"
        DATASET_NAME_2 = "city compliance dataset 2014"
        resp = self.client.post(
            reverse_lazy("api:v3:datasets-list") + "?organization_id=" + str(self.org.pk),
            data=json.dumps(
                {
                    "name": DATASET_NAME_1,
                }
            ),
            content_type="application/json",
        )
        data = resp.json()
        self.assertEqual(data["name"], DATASET_NAME_1)

        resp = self.client.post(
            reverse_lazy("api:v3:datasets-list") + "?organization_id=" + str(self.org.pk),
            data=json.dumps(
                {
                    "name": DATASET_NAME_2,
                }
            ),
            content_type="application/json",
        )
        data = resp.json()

        self.assertEqual(data["name"], DATASET_NAME_2)
        the_id = data["id"]

        # ensure future API changes to create_dataset are tested
        self.assertDictEqual(
            data,
            {
                "id": the_id,
                "name": DATASET_NAME_2,
                "status": "success",
            },
        )

        # test duplicate name
        resp = self.client.post(
            reverse_lazy("api:v3:datasets-list") + "?organization_id=" + str(self.org.pk),
            data=json.dumps(
                {
                    "name": DATASET_NAME_1,
                }
            ),
            content_type="application/json",
        )
        data_3 = resp.json()
        import_record = ImportRecord.objects.get(pk=data_3["id"])

        # test data set was created properly
        self.assertEqual(data_3["status"], "success")
        self.assertEqual(data_3["name"], DATASET_NAME_1)
        self.assertNotEqual(data_3["id"], data["id"])
        self.assertEqual(import_record.owner, self.user)
        self.assertEqual(import_record.last_modified_by, self.user)
        self.assertEqual(import_record.app, "seed")
        self.assertEqual(import_record.name, DATASET_NAME_1)
        self.assertEqual(self.org, import_record.super_organization)


class ProgressViewAccessTests(AccessLevelBaseTestCase):
    """Only users of a task's organization, and of its access level instance or an ancestor, can read its progress"""

    def setUp(self):
        super().setUp()
        self.sibling_level_instance = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        self.sibling_member_user_details = {"username": "sibling_member@demo.com", "password": "test_pass"}
        self.sibling_member_user = User.objects.create_user(**self.sibling_member_user_details)
        self.org.add_member(self.sibling_member_user, self.sibling_level_instance.pk, ROLE_MEMBER)
        self.root_viewer_user_details = {"username": "root_viewer@demo.com", "password": "test_pass"}
        self.root_viewer_user = User.objects.create_user(**self.root_viewer_user_details)
        self.org.add_member(self.root_viewer_user, self.org.root.id, ROLE_VIEWER)
        self.other_owner_details = {"username": "other_owner@demo.com", "password": "test_pass"}
        self.other_owner = User.objects.create_user(**self.other_owner_details)
        self.other_org, _, _ = create_organization(self.other_owner, "other-organization")

    def _login(self, user_details):
        self.client.logout()
        self.client.login(**user_details)

    def _get(self, user_details, progress_key):
        self._login(user_details)
        return self.client.get(reverse("api:v3:progress-detail", args=[progress_key]))

    def _progress_data(self, unique_id, func_name="test_func", **tags):
        progress_data = ProgressData(func_name=func_name, unique_id=unique_id, **tags)
        progress_data.total = 2
        progress_data.save()
        progress_data.step("Checking records", new_summary={"records": ["123 Main St"]})
        progress_data.add_file_info("building.xml", {"warnings": ["Missing gross floor area"]})
        return progress_data

    def _assert_readable(self, response):
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["progress"], 50)
        self.assertEqual(body["status_message"], "Checking records")
        self.assertEqual(body["summary"], {"records": ["123 Main St"]})
        self.assertEqual(body["file_info"], {"building.xml": {"warnings": ["Missing gross floor area"]}})

    def _assert_waiting(self, response, progress_key):
        # the same response as for an unknown key, so that it does not reveal that the task exists
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"progress_key": progress_key, "progress": 0, "status": "waiting"})

    def test_unknown_key(self):
        progress_key = ProgressData(func_name="test_func", unique_id="unknown").key
        delete_cache(progress_key)

        self._assert_waiting(self._get(self.root_owner_user_details, progress_key), progress_key)

    def test_root_task_is_only_readable_by_root_users(self):
        progress_data = self._progress_data("root", organization_id=self.org.id, access_level_instance_id=self.root_level_instance.id)

        # any role can read it, e.g., viewers, who can poll the progress of the analyses they can view
        for user_details in (
            self.superuser_details,
            self.root_owner_user_details,
            self.root_member_user_details,
            self.root_viewer_user_details,
        ):
            self._assert_readable(self._get(user_details, progress_data.key))

        for user_details in (self.child_member_user_details, self.sibling_member_user_details, self.other_owner_details):
            self._assert_waiting(self._get(user_details, progress_data.key), progress_data.key)

    def test_child_task_is_readable_by_its_and_ancestor_users(self):
        progress_data = self._progress_data("child", organization_id=self.org.id, access_level_instance_id=self.child_level_instance.id)

        for user_details in (self.superuser_details, self.root_member_user_details, self.child_member_user_details):
            self._assert_readable(self._get(user_details, progress_data.key))

        for user_details in (self.sibling_member_user_details, self.other_owner_details):
            self._assert_waiting(self._get(user_details, progress_data.key), progress_data.key)

    def test_organization_task_is_readable_by_organization_users(self):
        # a task that is not limited to an access level instance
        progress_data = self._progress_data("organization", organization_id=self.org.id)

        for user_details in (self.root_viewer_user_details, self.child_member_user_details, self.sibling_member_user_details):
            self._assert_readable(self._get(user_details, progress_data.key))

        self._assert_waiting(self._get(self.other_owner_details, progress_data.key), progress_data.key)

    def test_parent_organization_owners_can_read_sub_organization_owner_tasks(self):
        # a parent organization's owner who is a member of a sub-organization's child access level instance can start the
        # org-wide tasks that require an owner (see `requires_owner`), e.g., deleting a cycle
        sub_org, _, _ = create_organization(self.other_owner, "sub organization")
        sub_org.parent_org = self.other_org
        sub_org.access_level_names = ["root", "child"]
        sub_org.save()
        sub_child_level_instance = sub_org.add_new_access_level_instance(sub_org.root.id, "child")
        sub_org.add_member(self.child_member_user, sub_child_level_instance.pk, ROLE_MEMBER)
        self.other_org.add_member(self.child_member_user, self.other_org.root.id, ROLE_OWNER)
        root_tags = {"organization_id": sub_org.id, "access_level_instance_id": sub_org.root.id}
        owner_tasks = [
            self._progress_data(f"sub {func_name}", func_name=func_name, **root_tags)
            for func_name in ("delete_organization_and_inventory", "delete_organization_cycle", "save_raw_access_level_instances_data")
        ]
        # e.g., an import of the root's records, which they cannot access
        root_import_task = self._progress_data("sub root import", func_name="save_raw_data", **root_tags)
        child_task = self._progress_data("sub child", organization_id=sub_org.id, access_level_instance_id=sub_child_level_instance.id)
        sibling_task = self._progress_data(
            "sub sibling",
            organization_id=sub_org.id,
            access_level_instance_id=sub_org.add_new_access_level_instance(sub_org.root.id, "sibling").id,
        )

        for progress_data in [*owner_tasks, child_task]:
            self._assert_readable(self._get(self.child_member_user_details, progress_data.key))
        # but not the root's other tasks, or the tasks of other access level instances
        for progress_data in (root_import_task, sibling_task):
            self._assert_waiting(self._get(self.child_member_user_details, progress_data.key), progress_data.key)

    def test_task_with_access_level_instance_of_another_organization_is_denied(self):
        # nested-set bounds overlap between organizations, so another organization's root must not match
        progress_data = self._progress_data("mismatch", organization_id=self.org.id, access_level_instance_id=self.other_org.root.id)

        for user_details in (self.root_owner_user_details, self.child_member_user_details, self.other_owner_details):
            self._assert_waiting(self._get(user_details, progress_data.key), progress_data.key)

    def test_denied_reads_do_not_refresh_the_timeout(self):
        progress_data = self._progress_data("root", organization_id=self.org.id, access_level_instance_id=self.root_level_instance.id)

        with mock.patch("seed.views.v3.progress.get_cache", wraps=get_cache) as mock_get_cache:
            self._get(self.sibling_member_user_details, progress_data.key)
            mock_get_cache.assert_not_called()

            self._get(self.root_member_user_details, progress_data.key)
            mock_get_cache.assert_called_once_with(progress_data.key)

    def test_untagged_progress_only_includes_the_progress(self):
        # e.g., progress data cached before it was tagged with an organization
        progress_data = self._progress_data("untagged")
        progress_data.finish_with_error("Could not find 123 Main St", "Traceback")

        for user_details in (self.root_owner_user_details, self.other_owner_details):
            response = self._get(user_details, progress_data.key)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json(),
                {"progress_key": progress_data.key, "progress": 100, "status": "error", "func_name": "test_func", "total": 2},
            )

    def test_started_task_is_tagged(self):
        self._login(self.child_member_user_details)
        url = reverse("api:v3:tax_lot_properties-start-set-update-to-now") + f"?organization_id={self.org.id}"
        progress_key = self.client.get(url).json()["progress_key"]

        for user_details in (self.child_member_user_details, self.root_member_user_details):
            response = self._get(user_details, progress_key)
            self.assertEqual(response.json()["status"], "not-started")
            self.assertEqual(response.json()["access_level_instance_id"], self.child_level_instance.id)

        for user_details in (self.sibling_member_user_details, self.other_owner_details):
            self._assert_waiting(self._get(user_details, progress_key), progress_key)

    def test_progress_of_organization_deletion_remains_readable(self):
        self._login(self.root_owner_user_details)
        response = self.client.delete(reverse("api:v3:organizations-detail", args=[self.org.id]))
        self.assertEqual(response.status_code, 200)
        progress_key = response.json()["progress_key"]
        self.assertFalse(Organization.objects.filter(pk=self.org.id).exists())

        # its users can no longer be checked against the deleted organization, but can still see that it finished
        response = self._get(self.root_owner_user_details, progress_key)
        self.assertEqual(response.json()["progress"], 100)
        self.assertEqual(response.json()["status"], "success")
        self.assertNotIn("message", response.json())


class InventoryViewTests(AssertDictSubsetMixin, DeleteModelsTestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.column_factory = FakeColumnFactory(organization=self.org)
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        self.taxlot_factory = FakeTaxLotFactory(organization=self.org)
        self.taxlot_state_factory = FakeTaxLotStateFactory(organization=self.org)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=timezone.get_current_timezone()))
        self.status_label = StatusLabel.objects.create(name="test", super_organization=self.org)
        self.column_list_factory = FakeColumnListProfileFactory(organization=self.org)

        self.client.login(**user_details)

    def test_get_properties(self):
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["address_line_1"]], state.address_line_1)

    def test_get_properties_profile_id(self):
        state = self.property_state_factory.get_property_state(extra_data={"field_1": "value_1"})
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        # save all the columns in the state to the database so we can setup column list settings
        Column.save_column_names(state)
        # get the columnlistprofile (default) for all columns
        columnlistprofile = self.column_list_factory.get_columnlistprofile()

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={"profile_id": columnlistprofile.pk},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["field_1"]], state.extra_data["field_1"])

        # test with queryparam

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999&profile_id={columnlistprofile.pk}",
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["field_1"]], state.extra_data["field_1"])

    def test_get_properties_cycle_id(self):
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["address_line_1"]], state.address_line_1)

    def test_get_properties_property_extra_data(self):
        extra_data = {"is secret lair": True, "paint color": "pink", "number of secret gadgets": 5}
        state = self.property_state_factory.get_property_state(extra_data=extra_data)

        # Save the columns to the database that are in the extra data
        Column.save_column_names(state)

        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["address_line_1"]], state.address_line_1)
        # Extra data is not returned by default
        self.assertNotIn(column_name_mappings["is secret lair"], results)
        self.assertNotIn(column_name_mappings["number of secret gadgets"], results)
        self.assertNotIn(column_name_mappings["paint color"], results)

    def test_get_properties_select_all(self):
        state1 = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state1, id=1001)
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state, id=1004)
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state, id=1003)
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state, id=1002)

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&ids_only=true",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"]
        self.assertEqual(len(results), 4)
        self.assertEqual(results, [1001, 1002, 1003, 1004])

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&ids_only=TrUE",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"]
        self.assertEqual(len(results), 4)
        self.assertEqual(results, [1001, 1002, 1003, 1004])

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999&ids_only=not_true",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 4)
        self.assertEqual(results[column_name_mappings["address_line_1"]], state1.address_line_1)

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 4)
        self.assertEqual(results[column_name_mappings["address_line_1"]], state1.address_line_1)

    def test_get_properties_wrong_query_params(self):
        state1 = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state1, id=1001)

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999&ids_only=true",
            data={},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        result = response.json()
        self.assertEqual(result["success"], False)
        self.assertEqual(result["message"], 'Cannot pass query parameter "ids_only" with "per_page" or "page"')

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=9999&per_page=1&ids_only=true",
            data={},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=dog&ids_only=true",
            data={},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_get_properties_pint_fields(self):
        state = self.property_state_factory.get_property_state(self.org, gross_floor_area=3.14159)
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)
        params = {
            "organization_id": self.org.pk,
        }
        url = reverse("api:v3:properties-detail", args=[pv.id])
        response = self.client.get(url, params)
        result = response.json()
        self.assertEqual(result["state"]["gross_floor_area"], 3.14)

        # test writing the field -- does not work for pint fields, but other fields should persist fine
        url = reverse("api:v3:properties-detail", args=[pv.id]) + f"?organization_id={self.org.id}"
        params = {
            "state": {
                "gross_floor_area": 11235,
                "site_eui": 90.1,
            }
        }
        response = self.client.put(url, data=json.dumps(params), content_type="application/json")
        result = response.json()
        self.assertEqual(result["state"]["gross_floor_area"], 11235.00)
        self.assertEqual(result["state"]["site_eui"], 90.10)

    def test_update_pint_fields_with_modified_display_settings(self):
        self.org.display_units_area = "m**2"
        self.org.display_units_eui = "kWh/m**2/year"
        self.org.save()

        state = self.property_state_factory.get_property_state(self.org)
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        url = reverse("api:v3:properties-detail", args=[pv.id]) + f"?organization_id={self.org.id}"
        params = {
            "state": {
                "gross_floor_area": 11235,
                "site_eui": 90.1,
            }
        }
        response = self.client.put(url, data=json.dumps(params), content_type="application/json")
        result = response.json()
        self.assertEqual(result["state"]["gross_floor_area"], 11235.00)
        self.assertEqual(result["state"]["site_eui"], 90.10)

    def test_get_properties_with_taxlots(self):
        property_state = self.property_state_factory.get_property_state()
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(
            address_line_1=property_state.address_line_1, postal_code=property_state.postal_code
        )
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        results = response.json()
        self.assertEqual(len(results["results"]), 1)
        result = results["results"][0]
        self.assertEqual(len(result["related"]), 1)
        related = result["related"][0]
        self.assertEqual(related[column_name_mappings_related["postal_code"]], result[column_name_mappings["postal_code"]])
        # self.assertEqual(related['primary'], 'P')

    def test_get_properties_with_taxlots_with_footprints(self):
        property_state = self.property_state_factory.get_property_state(property_footprint="POLYGON ((0 0, 1 1, 1 0, 0 0))")

        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(
            address_line_1=property_state.address_line_1,
            postal_code=property_state.postal_code,
            taxlot_footprint="POLYGON ((0 0, 1 1, 1 0, 0 0))",
        )
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        results = response.json()
        self.assertEqual(len(results["results"]), 1)
        result = results["results"][0]
        self.assertEqual(len(result["related"]), 1)
        related = result["related"][0]
        self.assertEqual(related[column_name_mappings_related["postal_code"]], result[column_name_mappings["postal_code"]])

    def test_get_properties_taxlot_extra_data(self):
        extra_data = {"is secret lair": True, "paint color": "pink", "number of secret gadgets": 5}
        property_state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(
            address_line_1=property_state.address_line_1,
            postal_code=property_state.postal_code,
            extra_data=extra_data,
        )

        Column.save_column_names(taxlot_state)

        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "property"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(len(results["related"]), 1)
        # Extra data is not returned by default
        self.assertNotIn("is secret lair", column_name_mappings)
        self.assertNotIn("paint color", column_name_mappings)
        self.assertNotIn("number of secret gadgets", column_name_mappings)

    def test_get_properties_page_not_an_integer(self):
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=one&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()

        self.assertEqual(len(result["results"]), 1)
        pagination = result["pagination"]
        self.assertEqual(pagination["page"], 1)
        self.assertEqual(pagination["start"], 1)
        self.assertEqual(pagination["end"], 1)
        self.assertEqual(pagination["num_pages"], 1)
        self.assertEqual(pagination["has_next"], False)
        self.assertEqual(pagination["has_previous"], False)
        self.assertEqual(pagination["total"], 1)

    def test_get_properties_empty_page(self):
        response = self.client.post(
            f"/api/v3/properties/filter/?organization_id={self.org.pk}&page=10&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()
        self.assertEqual(len(result["results"]), 0)
        pagination = result["pagination"]
        self.assertEqual(pagination["page"], 1)
        self.assertEqual(pagination["start"], 0)
        self.assertEqual(pagination["end"], 0)
        self.assertEqual(pagination["num_pages"], 1)
        self.assertEqual(pagination["has_next"], False)
        self.assertEqual(pagination["has_previous"], False)
        self.assertEqual(pagination["total"], 0)

    def test_get_property(self):
        property_state = self.property_state_factory.get_property_state()
        property_property = self.property_factory.get_property()
        property_property.save()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        property_view.labels.add(self.status_label)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        params = {"organization_id": self.org.pk}
        response = self.client.get("/api/v3/properties/" + str(property_view.id) + "/", params)
        results = response.json()

        self.assertEqual(results["status"], "success")

        # there should be 1 history item now because we are creating an audit log entry
        self.assertEqual(len(results["history"]), 1)
        self.assertEqual(results["labels"], [self.status_label.pk])
        self.assertEqual(results["changed_fields"], None)

        expected_property = {
            "id": property_property.pk,
            "organization": self.org.pk,
            "parent_property": None,
        }
        self.assertDictContainsSubset(expected_property, results["property"])
        self.assertTrue(results["property"]["created"])

        state = results["state"]
        self.assertEqual(state["id"], property_state.pk)
        self.assertEqual(state["address_line_1"], property_state.address_line_1)

        rcycle = results["cycle"]
        self.assertEqual(rcycle["name"], "2010 Annual")
        self.assertEqual(rcycle["user"], self.user.pk)
        self.assertEqual(rcycle["organization"], self.org.pk)

        self.assertEqual(len(results["taxlots"]), 1)

        rtaxlot_view = results["taxlots"][0]
        self.assertEqual(rtaxlot_view["id"], taxlot_view.pk)
        self.assertEqual(rtaxlot_view["labels"], [])
        self.assertDictContainsSubset(
            {"id": taxlot.pk, "organization": self.org.pk},
            rtaxlot_view["taxlot"],
        )

        tcycle = rtaxlot_view["cycle"]
        self.assertEqual(tcycle["name"], "2010 Annual")
        self.assertEqual(tcycle["user"], self.user.pk)
        self.assertEqual(tcycle["organization"], self.org.pk)

        tstate = rtaxlot_view["state"]
        self.assertEqual(tstate["id"], taxlot_state.pk)
        self.assertEqual(tstate["address_line_1"], taxlot_state.address_line_1)

    def test_get_property_multiple_taxlots(self):
        property_state = self.property_state_factory.get_property_state()
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state_1 = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot_1 = TaxLot.objects.create(organization=self.org)
        taxlot_view_1 = TaxLotView.objects.create(taxlot=taxlot_1, state=taxlot_state_1, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view_1, cycle=self.cycle)
        taxlot_state_2 = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot_2 = TaxLot.objects.create(organization=self.org)
        taxlot_view_2 = TaxLotView.objects.create(taxlot=taxlot_2, state=taxlot_state_2, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view_2, cycle=self.cycle)
        params = {"organization_id": self.org.pk}
        response = self.client.get("/api/v3/properties/" + str(property_view.id) + "/", params)
        results = response.json()

        rcycle = results["cycle"]
        self.assertEqual(rcycle["name"], "2010 Annual")
        self.assertEqual(rcycle["user"], self.user.pk)
        self.assertEqual(rcycle["organization"], self.org.pk)

        self.assertEqual(len(results["taxlots"]), 2)
        results["taxlots"].sort(key=lambda x: x["id"])

        rtaxlot_view_1 = results["taxlots"][0]
        self.assertEqual(rtaxlot_view_1["id"], taxlot_view_1.pk)
        self.assertEqual(rtaxlot_view_1["labels"], [])
        self.assertDictContainsSubset(
            {"id": taxlot_1.pk, "organization": self.org.pk},
            rtaxlot_view_1["taxlot"],
        )

        tcycle_1 = rtaxlot_view_1["cycle"]
        self.assertEqual(tcycle_1["name"], "2010 Annual")
        self.assertEqual(tcycle_1["user"], self.user.pk)
        self.assertEqual(tcycle_1["organization"], self.org.pk)

        tstate_1 = rtaxlot_view_1["state"]
        self.assertEqual(tstate_1["id"], taxlot_state_1.pk)
        self.assertEqual(tstate_1["address_line_1"], taxlot_state_1.address_line_1)

        rtaxlot_view_2 = results["taxlots"][1]
        self.assertEqual(rtaxlot_view_2["id"], taxlot_view_2.pk)
        self.assertEqual(rtaxlot_view_2["labels"], [])
        self.assertDictContainsSubset(
            {"id": taxlot_2.pk, "organization": self.org.pk},
            rtaxlot_view_2["taxlot"],
        )

        tcycle_2 = rtaxlot_view_2["cycle"]
        self.assertEqual(tcycle_2["name"], "2010 Annual")
        self.assertEqual(tcycle_2["user"], self.user.pk)
        self.assertEqual(tcycle_2["organization"], self.org.pk)

        tstate_2 = rtaxlot_view_2["state"]
        self.assertEqual(tstate_2["id"], taxlot_state_2.pk)
        self.assertEqual(tstate_2["address_line_1"], taxlot_state_2.address_line_1)

        expected_property = {
            "id": property_property.pk,
            "organization": self.org.pk,
            "parent_property": None,
        }
        self.assertDictContainsSubset(expected_property, results["property"])
        state = results["state"]
        self.assertEqual(state["address_line_1"], property_state.address_line_1)
        self.assertEqual(state["id"], property_state.pk)

    def test_get_taxlots(self):
        property_state = self.property_state_factory.get_property_state(extra_data={"extra_data_field": "edfval"})
        Column.save_column_names(property_state)
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&page=1&per_page=999999999&cycle={self.cycle.pk}",
            data={},
            content_type="application/json",
        )
        results = response.json()["results"]

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "taxlot"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        self.assertEqual(len(results), 1)

        result = results[0]
        self.assertEqual(len(result["related"]), 1)
        self.assertEqual(result[column_name_mappings["address_line_1"]], taxlot_state.address_line_1)
        self.assertEqual(result[column_name_mappings["block_number"]], taxlot_state.block_number)

        related = result["related"][0]
        self.assertEqual(related[column_name_mappings_related["address_line_1"]], property_state.address_line_1)
        self.assertEqual(related[column_name_mappings_related["pm_parent_property_id"]], property_state.pm_parent_property_id)
        # self.assertEqual(related['calculated_taxlot_ids'], taxlot_state.jurisdiction_tax_lot_id)
        # self.assertEqual(related['calculated_taxlot_ids'], result[column_name_mappings['jurisdiction_tax_lot_id']])
        # self.assertEqual(related['primary'], 'P')
        self.assertNotIn(column_name_mappings_related["extra_data_field"], related)

    def test_get_taxlots_profile_id(self):
        state = self.taxlot_state_factory.get_taxlot_state(extra_data={"field_1": "value_1"})
        taxlot = self.taxlot_factory.get_taxlot()
        TaxLotView.objects.create(taxlot=taxlot, cycle=self.cycle, state=state)

        # save all the columns in the state to the database so we can setup column list settings
        Column.save_column_names(state)
        # get the columnlistprofile (default) for all columns
        columnlistprofile = self.column_list_factory.get_columnlistprofile(inventory_type=VIEW_LIST_TAXLOT)

        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "taxlot"):
            if not c["related"]:
                column_name_mappings[c["column_name"]] = c["name"]

        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={"profile_id": columnlistprofile.pk},
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["field_1"]], state.extra_data["field_1"])

        # test with queryparam

        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&page=1&per_page=999999999&profile_id={columnlistprofile.pk}",
            content_type="application/json",
        )
        result = response.json()
        results = result["results"][0]
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(results[column_name_mappings["field_1"]], state.extra_data["field_1"])

    def test_get_taxlots_no_cycle_id(self):
        property_state = self.property_state_factory.get_property_state()
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        results = response.json()["results"]

        self.assertEqual(len(results), 1)

        property_state_1 = self.property_state_factory.get_property_state()
        property_1 = self.property_factory.get_property()
        property_view_1 = PropertyView.objects.create(property=property_1, cycle=self.cycle, state=property_state_1)
        TaxLotProperty.objects.create(property_view=property_view_1, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "taxlot"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(len(result["results"][0]["related"]), 2)

        related_1 = result["results"][0]["related"][0]
        related_2 = result["results"][0]["related"][1]
        self.assertEqual(property_state.address_line_1, related_1[column_name_mappings_related["address_line_1"]])
        self.assertEqual(property_state_1.address_line_1, related_2[column_name_mappings_related["address_line_1"]])
        # self.assertEqual(taxlot_state.jurisdiction_tax_lot_id, related_1['calculated_taxlot_ids'])

    def test_get_taxlots_multiple_taxlots(self):
        property_state = self.property_state_factory.get_property_state(extra_data={"extra_data_field": "edfval"})
        Column.save_column_names(property_state)
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state_1 = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot_1 = TaxLot.objects.create(organization=self.org)
        taxlot_view_1 = TaxLotView.objects.create(taxlot=taxlot_1, state=taxlot_state_1, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view_1, cycle=self.cycle)
        taxlot_state_2 = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot_2 = TaxLot.objects.create(organization=self.org)
        taxlot_view_2 = TaxLotView.objects.create(taxlot=taxlot_2, state=taxlot_state_2, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view_2, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&cycle={self.cycle.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        results = response.json()["results"]
        self.assertEqual(len(results), 2)

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "taxlot"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        result = results[0]
        self.assertEqual(len(result["related"]), 1)
        self.assertEqual(result[column_name_mappings["address_line_1"]], taxlot_state_1.address_line_1)
        self.assertEqual(result[column_name_mappings["block_number"]], taxlot_state_1.block_number)

        related = result["related"][0]
        self.assertEqual(related[column_name_mappings_related["address_line_1"]], property_state.address_line_1)
        self.assertEqual(related[column_name_mappings_related["pm_parent_property_id"]], property_state.pm_parent_property_id)
        # calculated_taxlot_ids = related['calculated_taxlot_ids'].split('; ')
        # self.assertIn(str(taxlot_state_1.jurisdiction_tax_lot_id), calculated_taxlot_ids)
        # self.assertIn(str(taxlot_state_2.jurisdiction_tax_lot_id), calculated_taxlot_ids)
        # self.assertEqual(related['primary'], 'P')
        self.assertNotIn(column_name_mappings_related["extra_data_field"], related)

        result = results[1]
        self.assertEqual(len(result["related"]), 1)
        self.assertEqual(result[column_name_mappings["address_line_1"]], taxlot_state_2.address_line_1)
        self.assertEqual(result[column_name_mappings["block_number"]], taxlot_state_2.block_number)

        related = result["related"][0]
        self.assertEqual(related[column_name_mappings_related["address_line_1"]], property_state.address_line_1)
        self.assertEqual(related[column_name_mappings_related["pm_parent_property_id"]], property_state.pm_parent_property_id)

        # calculated_taxlot_ids = related['calculated_taxlot_ids'].split('; ')
        # self.assertIn(str(taxlot_state_1.jurisdiction_tax_lot_id), calculated_taxlot_ids)
        # self.assertIn(str(taxlot_state_2.jurisdiction_tax_lot_id), calculated_taxlot_ids)
        # self.assertEqual(related['primary'], 'P')
        self.assertNotIn(column_name_mappings_related["extra_data_field"], related)

    def test_get_taxlots_extra_data(self):
        property_state = self.property_state_factory.get_property_state()
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(
            postal_code=property_state.postal_code, extra_data={"extra_data_field": "edfval"}
        )
        Column.save_column_names(taxlot_state)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&cycle={self.cycle.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        results = response.json()["results"]

        column_name_mappings_related = {}
        column_name_mappings = {}
        for c in Column.retrieve_all(self.org.pk, "taxlot"):
            if c["related"]:
                column_name_mappings_related[c["column_name"]] = c["name"]
            else:
                column_name_mappings[c["column_name"]] = c["name"]

        self.assertEqual(len(results), 1)

        result = results[0]
        self.assertNotIn(column_name_mappings["extra_data_field"], result)

    def test_get_taxlots_page_not_an_integer(self):
        property_state = self.property_state_factory.get_property_state(extra_data={"extra_data_field": "edfval"})
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&cycle={self.cycle.pk}&page=bad&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()

        self.assertEqual(len(result["results"]), 1)
        pagination = result["pagination"]
        self.assertEqual(pagination["page"], 1)
        self.assertEqual(pagination["start"], 1)
        self.assertEqual(pagination["end"], 1)
        self.assertEqual(pagination["num_pages"], 1)
        self.assertEqual(pagination["has_next"], False)
        self.assertEqual(pagination["has_previous"], False)
        self.assertEqual(pagination["total"], 1)

    def test_get_taxlots_empty_page(self):
        property_state = self.property_state_factory.get_property_state(extra_data={"extra_data_field": "edfval"})
        property_property = self.property_factory.get_property()
        property_view = PropertyView.objects.create(property=property_property, cycle=self.cycle, state=property_state)
        taxlot_state = self.taxlot_state_factory.get_taxlot_state(postal_code=property_state.postal_code)
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        TaxLotProperty.objects.create(property_view=property_view, taxlot_view=taxlot_view, cycle=self.cycle)
        response = self.client.post(
            f"/api/v3/taxlots/filter/?organization_id={self.org.pk}&cycle={self.cycle.pk}&page=1&per_page=999999999",
            data={},
            content_type="application/json",
        )
        result = response.json()

        self.assertEqual(len(result["results"]), 1)
        pagination = result["pagination"]
        self.assertEqual(pagination["page"], 1)
        self.assertEqual(pagination["start"], 1)
        self.assertEqual(pagination["end"], 1)
        self.assertEqual(pagination["num_pages"], 1)
        self.assertEqual(pagination["has_next"], False)
        self.assertEqual(pagination["has_previous"], False)
        self.assertEqual(pagination["total"], 1)

    def test_get_taxlot(self):
        taxlot_state = self.taxlot_state_factory.get_taxlot_state()
        taxlot = TaxLot.objects.create(organization=self.org)
        taxlot_view = TaxLotView.objects.create(taxlot=taxlot, state=taxlot_state, cycle=self.cycle)
        taxlot_view.labels.add(self.status_label)

        property_state_1 = self.property_state_factory.get_property_state()
        property_property_1 = self.property_factory.get_property()
        property_view_1 = PropertyView.objects.create(property=property_property_1, cycle=self.cycle, state=property_state_1)
        TaxLotProperty.objects.create(property_view=property_view_1, taxlot_view=taxlot_view, cycle=self.cycle)

        property_state_2 = self.property_state_factory.get_property_state()
        property_property_2 = self.property_factory.get_property()
        property_view_2 = PropertyView.objects.create(property=property_property_2, cycle=self.cycle, state=property_state_2)
        TaxLotProperty.objects.create(property_view=property_view_2, taxlot_view=taxlot_view, cycle=self.cycle)

        params = {
            "organization_id": self.org.pk,
        }
        response = self.client.get("/api/v3/taxlots/" + str(taxlot_view.id) + "/", params)
        result = response.json()

        labels = result["labels"]
        self.assertEqual(labels, [self.status_label.pk])

        cycle = result["cycle"]
        self.assertEqual(cycle["id"], self.cycle.pk)
        self.assertEqual(cycle["name"], self.cycle.name)
        self.assertEqual(cycle["organization"], self.org.pk)
        self.assertEqual(cycle["user"], self.user.pk)

        properties = result["properties"]
        self.assertEqual(len(properties), 2)
        self.assertEqual(properties[0]["cycle"]["name"], self.cycle.name)
        self.assertEqual(properties[1]["cycle"]["name"], self.cycle.name)
        self.assertEqual(properties[0]["property"]["id"], property_property_1.pk)
        self.assertEqual(properties[1]["property"]["id"], property_property_2.pk)
        self.assertEqual(properties[0]["state"]["address_line_1"], property_state_1.address_line_1)
        self.assertEqual(properties[1]["state"]["address_line_1"], property_state_2.address_line_1)

        state = result["state"]
        self.assertEqual(state["id"], taxlot_state.pk)
        self.assertEqual(state["block_number"], taxlot_state.block_number)
        self.assertDictContainsSubset(
            {"id": taxlot.pk, "organization": self.org.pk},
            result["taxlot"],
        )

    def test_get_cycles(self):
        params = {
            "organization_id": self.org.pk,
            "page": 1,
            "per_page": 999999999,
        }
        response = self.client.get(reverse("api:v3:cycles-list"), params)
        results = response.json()
        self.assertEqual(results["status"], "success")

        self.assertEqual(len(results["cycles"]), 2)
        cycle = results["cycles"][0]
        self.assertEqual(cycle["id"], self.cycle.pk)
        self.assertEqual(cycle["name"], self.cycle.name)

        # invalid organization id returns 403 error
        params["organization_id"] = "invalid"
        response = self.client.get(reverse("api:v3:cycles-list"), params)
        self.assertEqual(403, response.status_code)

    def test_postoffice(self):
        # Create a template
        response = self.client.post(
            "/api/v3/postoffice/",
            {"organization_id": self.org.pk, "name": "Email Template", "subject": "Test", "content": "This is a test email."},
        )
        results = response.json()
        self.assertEqual(results["status"], "success")
        template = results["data"]

        # Get list of templates
        response = self.client.get("/api/v3/postoffice/", {"organization_id": self.org.pk})
        results = response.json()
        self.assertEqual(results["status"], "success")
        self.assertEqual(len(results["data"]), 1)

        # Update a template
        response = self.client.put(
            "/api/v3/postoffice/" + str(template["id"]) + "/",
            {"organization_id": self.org.pk, "name": "New Email Template"},
            content_type="application/json",
        )
        results = response.json()
        self.assertEqual(results["status"], "success")
        self.assertEqual(results["data"]["name"], "New Email Template")

        # Send email
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)
        response = self.client.post(
            "/api/v3/postoffice_email/",
            {
                "organization_id": self.org.pk,
                "from_email": "dummy@email.com",
                "template_id": template["id"],
                "inventory_id": pv.id,
                "inventory_type": "properties",
            },
        )
        results = response.json()
        self.assertEqual(results["status"], "success")

    def test_get_property_columns(self):
        self.column_factory.get_column("Property Extra Data Column", is_extra_data=True, table_name="PropertyState")
        self.column_factory.get_column("Taxlot Extra Data Column", is_extra_data=True, table_name="TaxLotState")
        params = {
            "organization_id": self.org.pk,
            "page": 1,
            "per_page": 999999999,
            "inventory_type": "property",
        }
        response = self.client.get("/api/v3/columns/", params)
        results = response.json()["columns"]

        self.assertTrue("id" in results[0])

        # go through and delete all the results.ids so that it is easy to do a compare
        for result in results:
            del result["id"]
            del result["name"]
            del result["organization_id"]

        pm_property_id_col = {
            "table_name": "PropertyState",
            "column_name": "pm_property_id",
            "display_name": "PM Property ID",
            "column_description": "PM Property ID",
            "data_type": "string",
            "geocoding_order": 0,
            "is_extra_data": False,
            "merge_protection": "Favor New",
            "sharedFieldType": "None",
            "pinnedLeft": True,
            "related": False,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": True,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(pm_property_id_col, results)

        expected_property_extra_data_column = {
            "table_name": "PropertyState",
            "column_name": "Property Extra Data Column",
            "display_name": "Property Extra Data Column",
            "column_description": "Property Extra Data Column",
            "is_extra_data": True,
            "merge_protection": "Favor New",
            "geocoding_order": 0,
            "data_type": "None",
            "sharedFieldType": "None",
            "related": False,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": False,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(expected_property_extra_data_column, results)

        expected_taxlot_extra_data_column = {
            "table_name": "TaxLotState",
            "column_name": "Taxlot Extra Data Column",
            "display_name": "Taxlot Extra Data Column (Tax Lot)",
            "column_description": "Taxlot Extra Data Column",
            "is_extra_data": True,
            "merge_protection": "Favor New",
            "geocoding_order": 0,
            "data_type": "None",
            "sharedFieldType": "None",
            "related": True,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": False,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(expected_taxlot_extra_data_column, results)

    def test_get_taxlot_columns(self):
        self.column_factory.get_column("Property Extra Data Column", is_extra_data=True, table_name="PropertyState")
        self.column_factory.get_column("Taxlot Extra Data Column", is_extra_data=True, table_name="TaxLotState")
        params = {
            "organization_id": self.org.pk,
            "inventory_type": "taxlot",
        }
        response = self.client.get("/api/v3/columns/", params)
        results = response.json()["columns"]

        self.assertTrue("id" in results[0])

        # go through and delete all the results.ids so that it is easy to do a compare
        for result in results:
            del result["id"]
            del result["name"]
            del result["organization_id"]

        jurisdiction_tax_lot_id_col = {
            "table_name": "TaxLotState",
            "column_name": "jurisdiction_tax_lot_id",
            "display_name": "Jurisdiction Tax Lot ID",
            "column_description": "Jurisdiction Tax Lot ID",  # hoping this solves the error
            "is_extra_data": False,
            "merge_protection": "Favor New",
            "data_type": "string",
            "geocoding_order": 0,
            "sharedFieldType": "None",
            "related": False,
            "pinnedLeft": True,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": True,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(jurisdiction_tax_lot_id_col, results)

        expected_property_extra_data_column = {
            "table_name": "PropertyState",
            "column_name": "Property Extra Data Column",
            "display_name": "Property Extra Data Column (Property)",
            "column_description": "Property Extra Data Column",  # for some reason this one uses column_name but the one above uses display_name
            "is_extra_data": True,
            "merge_protection": "Favor New",
            "geocoding_order": 0,
            "data_type": "None",
            "sharedFieldType": "None",
            "related": True,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": False,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(expected_property_extra_data_column, results)

        expected_taxlot_extra_data_column = {
            "table_name": "TaxLotState",
            "column_name": "Taxlot Extra Data Column",
            "display_name": "Taxlot Extra Data Column",
            "column_description": "Taxlot Extra Data Column",  # Not sure which field this is based on since column_name and display_name are identical
            "is_extra_data": True,
            "merge_protection": "Favor New",
            "geocoding_order": 0,
            "data_type": "None",
            "sharedFieldType": "None",
            "related": False,
            "unit_name": None,
            "unit_type": None,
            "is_matching_criteria": False,
            "recognize_empty": False,
            "comstock_mapping": None,
            "derived_column": None,
            "is_excluded_from_hash": False,
            "is_updating": False,
        }
        self.assertIn(expected_taxlot_extra_data_column, results)
