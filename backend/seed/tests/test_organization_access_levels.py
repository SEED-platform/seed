"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import os
import shutil
import time
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.test.utils import CaptureQueriesContext
from django.urls import reverse_lazy

from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import Column, Organization, Property, TaxLot
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyViewFactory
from seed.tests.test_import_file_views import date_out_of_range_xlsx
from seed.tests.util import AccessLevelBaseTestCase
from seed.views.v3 import access_levels
from seed.views.v3.access_levels import _uploads_subdir
from seed.views.v3.uploads import get_upload_path


class TestOrganizationViews(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)

    def _upload_data_file(self, filename, org_id=None):
        """Copy a test data file into the organization's uploads directory, as `importer` saves it, and return its path"""
        path = get_upload_path(os.path.join(_uploads_subdir(org_id or self.org.id), filename))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", filename), path)
        self.addCleanup(os.remove, path)
        return path

    def test_access_level_tree(self):
        url = reverse_lazy(
            "api:v3:organization-access_levels-tree",
            args=[self.org.id],
        )
        url_descendant = reverse_lazy("api:v3:organization-access_levels-descendant-tree", args=[self.org.id])
        sibling = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        child_dict = {
            "id": self.child_level_instance.pk,
            "name": "child",
            "organization": self.org.id,
            "path": {"root": "root", "child": "child"},
        }
        sibling_dict = {
            "id": sibling.pk,
            "name": "sibling",
            "organization": self.org.id,
            "path": {"root": "root", "child": "sibling"},
        }

        root_dict = {
            "id": self.org.root.pk,
            "name": self.root_level_instance.name,
            "organization": self.org.id,
            "path": {"root": "root"},
        }

        # get tree & descendant tree
        self.login_as_root_member()
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)
        assert result == {
            "access_level_names": ["root", "child"],
            "access_level_tree": [{**root_dict, "children": [child_dict, sibling_dict]}],
        }
        raw_result = self.client.get(url_descendant)
        result = json.loads(raw_result.content)
        assert result == {
            "access_level_names": ["root", "child"],
            "access_level_tree": [{**root_dict, "children": [child_dict, sibling_dict]}],
        }

        self.login_as_child_member()
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)
        assert result == {
            "access_level_names": ["root", "child"],
            "access_level_tree": [{**root_dict, "children": [child_dict]}],
        }
        raw_result = self.client.get(url_descendant)
        result = json.loads(raw_result.content)
        assert result == {
            "access_level_names": ["child"],
            "access_level_tree": [child_dict],
        }

    def test_edit_access_level_names(self):
        # get default access_level_names
        url = reverse_lazy("api:v3:organization-access_levels-tree", args=[self.org.id])
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)
        assert result["access_level_names"] == ["root", "child"]

        # get update access level names
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["new name", "boo"]}),
            content_type="application/json",
        )
        result = json.loads(raw_result.content)
        assert result == ["new name", "boo"]

        assert Organization.objects.get(pk=self.org.id).access_level_names == ["new name", "boo"]

    def test_edit_access_level_names_column_names(self):
        # get update access level names
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["Address Line 1", "boo"]}),
            content_type="application/json",
        )
        assert raw_result.status_code == 400

    def test_edit_access_level_names_delete_root(self):
        # get try to clear access_level_names
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": []}),
            content_type="application/json",
        )
        assert raw_result.status_code == 400

    def test_edit_access_level_names_delete_level(self):
        # get try to add too few levels
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["just one"]}),
            content_type="application/json",
        )

        assert raw_result.status_code == 200
        assert AccessLevelInstance.objects.count() == 1
        assert AccessLevelInstance.objects.first().name == "root"

    def test_edit_access_level_names_duplicates(self):
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["hip", "hip"]}),
            content_type="application/json",
        )
        assert raw_result.status_code == 400

    def test_edit_access_level_names_column_name_collision(self):
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["Address Line 1"]}),
            content_type="application/json",
        )
        assert raw_result.status_code == 400

    def test_edit_access_level_names_column_name_collision_with_column_name(self):
        # Imports map to the underlying column name, so it cannot be an access level name either
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"access_level_names": ["root", "pm_property_id"]}),
            content_type="application/json",
        )
        assert raw_result.status_code == 400
        assert "pm_property_id" in json.loads(raw_result.content)["message"]
        assert Organization.objects.get(pk=self.org.id).access_level_names == ["root", "child"]

    def test_edit_access_level_names_rejected_names_keep_deleted_levels(self):
        # removing a level deletes its instances, but not when the new names are rejected
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(url, data=json.dumps({"access_level_names": ["pm_property_id"]}), content_type="application/json")
        assert raw_result.status_code == 400
        assert Organization.objects.get(pk=self.org.id).access_level_names == ["root", "child"]
        assert AccessLevelInstance.objects.filter(pk=self.child_level_instance.pk).exists()

    def test_edit_access_level_names_ignores_access_level_mapping_columns(self):
        # importing access level data creates a mapping column named after the access level, with a blank table_name
        Column.objects.create(organization=self.org, table_name="", column_name="child", is_extra_data=False)
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        raw_result = self.client.post(
            url, data=json.dumps({"access_level_names": ["root", "child", "grandchild"]}), content_type="application/json"
        )
        assert raw_result.status_code == 200
        assert Organization.objects.get(pk=self.org.id).access_level_names == ["root", "child", "grandchild"]

    def test_add_new_access_level_instance(self):
        url = reverse_lazy("api:v3:organization-access_levels-add-instance", args=[self.org.id])
        raw_result = self.client.post(
            url,
            data=json.dumps({"parent_id": self.org.root.pk, "name": "aunt"}),
            content_type="application/json",
        )
        assert raw_result.status_code == 201

        # get new access_level_instance
        aunt = AccessLevelInstance.objects.get(organization=self.org, name="aunt")

        # check result
        result = json.loads(raw_result.content)
        assert result == {
            "access_level_names": ["root", "child"],
            "access_level_tree": [
                {
                    "id": self.org.root.pk,
                    "name": self.root_level_instance.name,
                    "organization": self.org.id,
                    "path": {"root": "root"},
                    "children": [
                        {
                            "id": aunt.pk,
                            "name": "aunt",
                            "organization": self.org.id,
                            "path": {"root": "root", "child": "aunt"},
                        },
                        {
                            "id": self.child_level_instance.pk,
                            "name": "child",
                            "organization": self.org.id,
                            "path": {"root": "root", "child": "child"},
                        },
                    ],
                }
            ],
        }

    def test_add_alis_from_file_bad1(self):
        """This test makes sure that import files will fail when incorrect
        access level names (headers) are provided"""
        self.org.access_level_names = ["top level", "Sector", "Sub Sector", "Partner"]
        self.org.save()

        filename = "access-levels-wrong1.xlsx"
        uploaded_filepath = self._upload_data_file(filename)
        url = reverse_lazy("api:v3:organization-access_levels-start-save-data", args=[self.org.id])
        raw_result = self.client.post(url, data=json.dumps({"filename": uploaded_filepath}), content_type="application/json")
        # 200 - process ok
        assert raw_result.status_code == 200
        result = json.loads(raw_result.content)
        assert result["message"] == "Invalid Column Name: \"'partner'\""
        assert result["status"] == "error"

    def test_add_alis_from_file_bad2(self):
        """This test makes sure that import files will fail when additional
        access level columns that do not exist in the hierarchy are provided"""
        self.org.access_level_names = ["top level", "Sector", "Sub Sector", "Partner"]
        self.org.save()

        filename = "access-levels-wrong2.xlsx"
        uploaded_filepath = self._upload_data_file(filename)
        url = reverse_lazy("api:v3:organization-access_levels-start-save-data", args=[self.org.id])
        raw_result = self.client.post(url, data=json.dumps({"filename": uploaded_filepath}), content_type="application/json")
        # 200 - process finishes without crashing
        assert raw_result.status_code == 200
        result = json.loads(raw_result.content)
        assert result["message"] == {
            "Test Partner 1": {
                "message": "Error reading CSV data row: {'sector': 'Test', 'sub sector': 'Sub Test', 'partner': 'Test Partner 1', 'extra': 'wrong'}...no access level for column extra found"
            }
        }

    def test_add_alis_from_file_bad3(self):
        """This test makes sure that import files will fail when the file
        is incorrectly filled out (no data in col 1 but data in col 2, etc.)"""

        self.org.access_level_names = ["top level", "Sector", "Sub Sector", "Partner"]
        self.org.save()

        filename = "access-levels-wrong3.xlsx"
        uploaded_filepath = self._upload_data_file(filename)
        url = reverse_lazy("api:v3:organization-access_levels-start-save-data", args=[self.org.id])
        raw_result = self.client.post(url, data=json.dumps({"filename": uploaded_filepath}), content_type="application/json")
        # 200 - process finishes without crashing
        assert raw_result.status_code == 200
        result = json.loads(raw_result.content)
        assert result["message"] == {
            "Test3 Partner2": {
                "message": "Blank value for column sector in CSV data row: {'sector': '', 'sub sector': 'Test3Sub2', 'partner': 'Test3 Partner2'}...skipping"
            },
            "Test3 Partner3": {
                "message": "Blank value for column sector in CSV data row: {'sector': '', 'sub sector': '', 'partner': 'Test3 Partner3'}...skipping"
            },
        }

    def test_add_access_level_instances_from_file(self):
        self.org.access_level_names = ["top level", "Sector", "Sub Sector", "Partner"]
        self.org.save()

        self.child_level_instance.delete()

        filename = "access-level-instances.xlsx"
        uploaded_filepath = self._upload_data_file(filename)
        url = reverse_lazy("api:v3:organization-access_levels-start-save-data", args=[self.org.id])
        raw_result = self.client.post(url, data=json.dumps({"filename": uploaded_filepath}), content_type="application/json")

        assert raw_result.status_code == 200

        # todo: deal with the progress loop
        # instead of dealing with the progress loop, just wait a bit
        time.sleep(20)

        # spot check the tree now
        url = reverse_lazy(
            "api:v3:organization-access_levels-tree",
            args=[self.org.id],
        )

        # get tree
        raw_result = self.client.get(url)
        result = json.loads(raw_result.content)
        assert result["access_level_tree"][0]["id"] == self.org.root.pk
        assert len(result["access_level_tree"][0]["children"]) == 8
        assert len(result["access_level_tree"][0]["children"][0]["children"][0]["children"]) == 8

        # retrieve the last access level instance
        _ = AccessLevelInstance.objects.get(organization=self.org, name="Company H")

    def test_can_delete_instance(self):
        self.org.access_level_names += ["2nd gen", "3rd gen"]
        ali = self.org.add_new_access_level_instance(self.org.root.pk, "child")

        url = reverse_lazy(
            "api:v3:organization-access_levels-can-delete-instance",
            args=[self.org.id, ali.pk],
        )
        result = self.client.get(url)
        assert result.json()["can_delete"]

    def test_can_delete_instance_has_relation(self):
        self.org.access_level_names += ["2nd gen", "3rd gen"]
        ali = self.org.add_new_access_level_instance(self.org.root.pk, "child")

        self.taxlot = TaxLot.objects.create(organization=self.org, access_level_instance=ali)

        url = reverse_lazy(
            "api:v3:organization-access_levels-can-delete-instance",
            args=[self.org.id, ali.pk],
        )
        result = self.client.get(url)
        assert not result.json()["can_delete"]
        assert result.json()["reasons"] == ["Has 1 related Taxlot"]

    def test_can_delete_instance_child_has_relation(self):
        self.org.access_level_names += ["2nd gen", "3rd gen"]
        ali = self.org.add_new_access_level_instance(self.org.root.pk, "me")
        child = self.org.add_new_access_level_instance(ali.pk, "child")

        self.taxlot = TaxLot.objects.create(organization=self.org, access_level_instance=child)

        url = reverse_lazy(
            "api:v3:organization-access_levels-can-delete-instance",
            args=[self.org.id, ali.pk],
        )
        result = self.client.get(url)
        assert not result.json()["can_delete"]
        assert result.json()["reasons"] == ["Has 1 related Taxlot"]

    def test_delete_instance(self):
        self.org.access_level_names += ["2nd gen", "3rd gen"]

        self.taxlot = TaxLot.objects.create(organization=self.org, access_level_instance=self.child_level_instance)

        url = reverse_lazy(
            "api:v3:organization-access_levels-delete-instance",
            args=[self.org.id, self.child_level_instance.pk],
        )
        result = self.client.delete(url)

        assert result.status_code == 204
        assert AccessLevelInstance.objects.count() == 1
        assert TaxLot.objects.count() == 0

    def test_delete_instance_root(self):
        url = reverse_lazy(
            "api:v3:organization-access_levels-delete-instance",
            args=[self.org.id, self.org.root.pk],
        )
        result = self.client.delete(url)

        assert result.status_code == 400

    def test_lowest_common_ancestor(self):
        """
        find the lowest common ALI in a group.

        ALI Tree:
                          root
                        /      \
                     child     sibling
                    /    \
        grandchild a     grandchild b
        """
        self.org.access_level_names += ["grand_child"]

        self.sibling_level_instance = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        self.grand_child_a_level_instance = self.org.add_new_access_level_instance(self.child_level_instance.id, "grandchild a")
        self.grand_child_b_level_instance = self.org.add_new_access_level_instance(self.child_level_instance.id, "grandchild b")
        self.org.save()

        self.p1 = Property.objects.create(organization=self.org, access_level_instance=self.org.root)
        self.p2 = Property.objects.create(organization=self.org, access_level_instance=self.child_level_instance)
        self.p3 = Property.objects.create(organization=self.org, access_level_instance=self.sibling_level_instance)
        self.p4 = Property.objects.create(organization=self.org, access_level_instance=self.grand_child_a_level_instance)
        self.p5 = Property.objects.create(organization=self.org, access_level_instance=self.grand_child_b_level_instance)

        url = reverse_lazy(
            "api:v3:organization-access_levels-lowest-common-ancestor",
            args=[self.org.id],
        )
        data = {"inventory_type": "property", "inventory_ids": [self.p1.id, self.p2.id, self.p3.id, self.p4.id, self.p5.id]}

        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        result = result.json()["data"]
        assert self.org.root.id == result["id"]
        assert self.org.root.name == result["name"]

        data["inventory_ids"] = [self.p2.id, self.p4.id, self.p5.id]
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        result = result.json()["data"]
        assert self.child_level_instance.id == result["id"]
        assert self.child_level_instance.name == result["name"]

        data["inventory_ids"] = [self.p5.id]
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        result = result.json()["data"]
        assert self.grand_child_b_level_instance.id == result["id"]
        assert self.grand_child_b_level_instance.name == result["name"]

    def test_ali_filter_by_views(self):
        self.sibling_level_instance = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        self.org.save()

        p2a = self.property_factory.get_property(organization=self.org, access_level_instance=self.child_level_instance)
        p2b = self.property_factory.get_property(organization=self.org, access_level_instance=self.child_level_instance)
        p3a = self.property_factory.get_property(organization=self.org, access_level_instance=self.sibling_level_instance)
        p3b = self.property_factory.get_property(organization=self.org, access_level_instance=self.sibling_level_instance)

        self.v1a = self.property_view_factory.get_property_view()
        self.v1b = self.property_view_factory.get_property_view()
        self.v2a = self.property_view_factory.get_property_view(prprty=p2a)
        self.v2b = self.property_view_factory.get_property_view(prprty=p2b)
        self.v3a = self.property_view_factory.get_property_view(prprty=p3a)
        self.v3b = self.property_view_factory.get_property_view(prprty=p3b)

        url = reverse_lazy(
            "api:v3:organization-access_levels-filter-by-views",
            args=[self.org.id],
        )
        data = {
            "inventory_type": "property",
            "view_ids": [self.v1a.id, self.v1b.id, self.v2a.id, self.v2b.id, self.v3a.id, self.v3b.id],
        }
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        alis = result.json()["access_level_instance_ids"]
        assert len(alis) == 3

        data["view_ids"] = [self.v2a.id, self.v2b.id, self.v3a.id, self.v3b.id]
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        alis = result.json()["access_level_instance_ids"]
        assert len(alis) == 2

        data["view_ids"] = [self.v3a.id, self.v3b.id]
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        alis = result.json()["access_level_instance_ids"]
        assert len(alis) == 1
        assert alis == [self.sibling_level_instance.id]

    def test_add_instance_rejects_parent_from_another_org(self):
        other_org = Organization.objects.create(name="other org")

        self.login_as_root_owner()
        url = reverse_lazy("api:v3:organization-access_levels-add-instance", args=[self.org.id])
        result = self.client.post(
            url, data=json.dumps({"parent_id": other_org.root.pk, "name": "intruder"}), content_type="application/json"
        )
        assert result.status_code == 400
        assert not AccessLevelInstance.objects.filter(name="intruder").exists()

        # a parent in the organization is still accepted
        result = self.client.post(url, data=json.dumps({"parent_id": self.org.root.pk, "name": "aunt"}), content_type="application/json")
        assert result.status_code == 201
        assert AccessLevelInstance.objects.filter(organization=self.org, name="aunt").exists()

    def test_add_instance_rejects_duplicate_sibling_name(self):
        self.org.access_level_names = ["root", "child", "grandchild"]
        self.org.save()
        url = reverse_lazy("api:v3:organization-access_levels-add-instance", args=[self.org.id])

        result = self.client.post(url, data=json.dumps({"parent_id": self.org.root.pk, "name": "child"}), content_type="application/json")
        assert result.status_code == 400
        assert "already exists" in result.json()["message"]
        assert AccessLevelInstance.objects.filter(organization=self.org, name="child").count() == 1

        # the same name under a different parent is accepted
        result = self.client.post(
            url, data=json.dumps({"parent_id": self.child_level_instance.pk, "name": "child"}), content_type="application/json"
        )
        assert result.status_code == 201
        assert AccessLevelInstance.objects.filter(organization=self.org, name="child").count() == 2

    def test_edit_instance_rejects_duplicate_sibling_name(self):
        sibling = self.org.add_new_access_level_instance(self.org.root.id, "sibling")

        url = reverse_lazy("api:v3:organization-access_levels-edit-instance", args=[self.org.id, sibling.pk])
        result = self.client.put(url, data=json.dumps({"name": "child"}), content_type="application/json")
        assert result.status_code == 400
        assert "already exists" in result.json()["message"]
        sibling.refresh_from_db()
        assert sibling.name == "sibling"

        # saving an instance with its own name is still accepted
        url = reverse_lazy("api:v3:organization-access_levels-edit-instance", args=[self.org.id, self.child_level_instance.pk])
        result = self.client.put(url, data=json.dumps({"name": "child"}), content_type="application/json")
        assert result.status_code == 200

        # roots of other organizations are not siblings
        other_org = Organization.objects.create(name="other org")
        url = reverse_lazy("api:v3:organization-access_levels-edit-instance", args=[self.org.id, self.org.root.pk])
        result = self.client.put(url, data=json.dumps({"name": other_org.root.name}), content_type="application/json")
        assert result.status_code == 200
        assert AccessLevelInstance.objects.get(pk=self.org.root.pk).name == other_org.root.name

    def test_add_instance_rejects_duplicate_added_while_waiting_for_lock(self):
        """A request that read the parent before another request added a child with the same name must still see
        that child once it holds the lock"""
        self.org.access_level_names = ["root", "child", "grandchild"]
        self.org.save()
        parent = self.child_level_instance  # has no children, so its nested-set range is empty until one is added
        lock = access_levels._lock_access_level_tree

        def lock_after_concurrent_add(org):
            lock(org)
            # the competing request committed its child after this request read the parent
            self.org.add_new_access_level_instance(parent.pk, "grandchild")

        url = reverse_lazy("api:v3:organization-access_levels-add-instance", args=[self.org.id])
        with patch.object(access_levels, "_lock_access_level_tree", side_effect=lock_after_concurrent_add):
            result = self.client.post(url, data=json.dumps({"parent_id": parent.pk, "name": "grandchild"}), content_type="application/json")
        assert result.status_code == 400
        assert "already exists" in result.json()["message"]
        assert AccessLevelInstance.objects.filter(organization=self.org, name="grandchild").count() == 1

    def test_add_and_edit_instance_lock_the_organization(self):
        """Adding and renaming instances lock the organization's row, so concurrent requests can't both pass the
        sibling-name check"""
        org_table = Organization._meta.db_table

        def locks_organization(queries):
            return any("FOR UPDATE" in query["sql"] and f'"{org_table}"' in query["sql"] for query in queries)

        url = reverse_lazy("api:v3:organization-access_levels-add-instance", args=[self.org.id])
        with CaptureQueriesContext(connection) as context:
            result = self.client.post(
                url, data=json.dumps({"parent_id": self.org.root.pk, "name": "locked"}), content_type="application/json"
            )
        assert result.status_code == 201
        assert locks_organization(context.captured_queries)

        instance = AccessLevelInstance.objects.get(organization=self.org, name="locked")
        url = reverse_lazy("api:v3:organization-access_levels-edit-instance", args=[self.org.id, instance.pk])
        with CaptureQueriesContext(connection) as context:
            result = self.client.put(url, data=json.dumps({"name": "renamed"}), content_type="application/json")
        assert result.status_code == 200
        assert locks_organization(context.captured_queries)
        instance.refresh_from_db()
        assert instance.name == "renamed"

        # removing a level locks the organization before deleting its instances
        url = reverse_lazy("api:v3:organization-access_levels-access-level-names", args=[self.org.id])
        with CaptureQueriesContext(connection) as context:
            result = self.client.post(url, data=json.dumps({"access_level_names": ["root"]}), content_type="application/json")
        assert result.status_code == 200
        ali_table = AccessLevelInstance._meta.db_table
        sqls = [query["sql"] for query in context.captured_queries]
        lock = next(i for i, sql in enumerate(sqls) if "FOR UPDATE" in sql and f'"{org_table}"' in sql)
        delete = next(i for i, sql in enumerate(sqls) if sql.startswith("DELETE") and f'"{ali_table}"' in sql)
        assert lock < delete
        assert not AccessLevelInstance.objects.filter(organization=self.org, depth__gt=1).exists()

    def test_importer_rejects_unreadable_spreadsheets(self):
        url = reverse_lazy("api:v3:organization-access_levels-importer", args=[self.org.id])
        body = encode_multipart(BOUNDARY, {"file": SimpleUploadedFile("levels.xlsx", date_out_of_range_xlsx())})
        response = self.client.put(url, data=body, content_type=MULTIPART_CONTENT)
        assert response.status_code == 400
        assert "outside the limits for dates" in response.json()["message"]

    def test_add_alis_from_file_rejects_files_outside_uploads(self):
        self.org.access_level_names = ["top level", "Sector", "Sub Sector", "Partner"]
        self.org.save()
        self.child_level_instance.delete()

        url = reverse_lazy("api:v3:organization-access_levels-start-save-data", args=[self.org.id])
        data_filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "access-level-instances.xlsx")
        uploaded_filepath = self._upload_data_file("access-level-instances.xlsx")
        uploads_dir = os.path.dirname(uploaded_filepath)
        escaping_filepath = os.path.join(uploads_dir, os.path.relpath(data_filepath, uploads_dir))
        other_org = Organization.objects.create(name="other org")
        other_org_filepath = self._upload_data_file("access-level-instances.xlsx", org_id=other_org.id)
        for filename in [data_filepath, escaping_filepath, other_org_filepath, 1]:
            raw_result = self.client.post(url, data=json.dumps({"filename": filename}), content_type="application/json")
            assert raw_result.status_code == 400
            assert raw_result.json()["status"] == "error"
        assert not AccessLevelInstance.objects.filter(organization=self.org, name="Company H").exists()

        # the file uploaded by `importer` is still accepted
        raw_result = self.client.post(url, data=json.dumps({"filename": uploaded_filepath}), content_type="application/json")
        assert raw_result.status_code == 200
        assert raw_result.json()["status"] != "error"

    def test_lowest_common_ancestor_is_scoped_to_org_and_user_access_level(self):
        sibling = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        root_property = Property.objects.create(organization=self.org, access_level_instance=self.org.root)
        child_property = Property.objects.create(organization=self.org, access_level_instance=self.child_level_instance)
        sibling_property = Property.objects.create(organization=self.org, access_level_instance=sibling)
        other_org = Organization.objects.create(name="other org")
        other_property = Property.objects.create(organization=other_org, access_level_instance=other_org.root)

        url = reverse_lazy("api:v3:organization-access_levels-lowest-common-ancestor", args=[self.org.id])

        def lowest_common_ancestor(inventory_ids):
            data = {"inventory_type": "property", "inventory_ids": inventory_ids}
            result = self.client.post(url, data=json.dumps(data), content_type="application/json")
            assert result.status_code == 200
            return result.json()["data"]

        # root owner: the ancestor comes from this org's tree, and other orgs' inventory is ignored
        self.login_as_root_owner()
        assert lowest_common_ancestor([root_property.id, child_property.id])["id"] == self.org.root.id
        assert lowest_common_ancestor([other_property.id]) is None

        # child member: inventory outside their access level instance is ignored
        self.login_as_child_member()
        assert lowest_common_ancestor([child_property.id])["id"] == self.child_level_instance.id
        assert lowest_common_ancestor([sibling_property.id]) is None
        assert lowest_common_ancestor([child_property.id, sibling_property.id])["id"] == self.child_level_instance.id

    def test_ali_filter_by_views_taxlots_and_user_access_level(self):
        sibling = self.org.add_new_access_level_instance(self.org.root.id, "sibling")
        child_view = self.taxlot_view_factory.get_taxlot_view(
            taxlot=self.taxlot_factory.get_taxlot(access_level_instance=self.child_level_instance)
        )
        sibling_view = self.taxlot_view_factory.get_taxlot_view(taxlot=self.taxlot_factory.get_taxlot(access_level_instance=sibling))

        url = reverse_lazy("api:v3:organization-access_levels-filter-by-views", args=[self.org.id])
        data = {"inventory_type": "taxlots", "view_ids": [child_view.id, sibling_view.id]}

        # tax lot views resolve to the tax lots' access level instances
        self.login_as_root_owner()
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        assert sorted(result.json()["access_level_instance_ids"]) == sorted([self.child_level_instance.id, sibling.id])

        # child member: access level instances outside their own are excluded
        self.login_as_child_member()
        result = self.client.post(url, data=json.dumps(data), content_type="application/json")
        assert result.json()["access_level_instance_ids"] == [self.child_level_instance.id]
