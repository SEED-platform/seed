"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json

from django.urls import reverse

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.models import (
    AUDIT_USER_CREATE,
    DATA_STATE_MATCHING,
    MERGE_STATE_NEW,
    Property,
    PropertyState,
    PropertyView,
    TaxLot,
    TaxLotAuditLog,
    TaxLotProperty,
    TaxLotState,
    TaxLotView,
)
from seed.test_helpers.fake import FakeCycleFactory
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization

INVENTORY_MODELS = (Property, PropertyState, PropertyView, TaxLot, TaxLotState, TaxLotView, TaxLotProperty)


class InventoryCreateTests(AccessLevelBaseTestCase):
    """Creating tax lots, and creating a property and a tax lot together"""

    def setUp(self):
        super().setUp()
        self.cycle = self.cycle_factory.get_cycle()
        self.login_as_root_member()

    def post(self, inventory_type, **body):
        url = reverse(f"api:v3:{inventory_type}-list") + f"?organization_id={self.org.pk}"
        # Python writes infinity as `Infinity`, which isn't JSON, but reads 1e400 as infinity
        data = json.dumps({"cycle_id": self.cycle.id, **body}).replace("Infinity", "1e400")
        return self.client.post(url, data, content_type="application/json")

    def assert_rejected(self, response, status_code, message=None):
        """Nothing is created by a rejected request"""
        self.assertEqual(response.status_code, status_code, response.content)
        if message:
            self.assertEqual(response.json()["message"], message)
        self.assertEqual([model.objects.count() for model in INVENTORY_MODELS], [0] * len(INVENTORY_MODELS))

    def test_create_taxlot(self):
        self.column_factory.get_column("zoning", is_extra_data=True, table_name="TaxLotState")
        state = {"jurisdiction_tax_lot_id": "TL-1", "city": "", "extra_data": {"zoning": "R1", "unknown": "x"}}

        response = self.post("taxlots", state=state)

        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        view = TaxLotView.objects.get()
        self.assertEqual((data["taxlot_view_id"], data["taxlot_state_id"], data["taxlot_id"]), (view.id, view.state_id, view.taxlot_id))
        self.assertEqual(data["view"]["state"]["jurisdiction_tax_lot_id"], "TL-1")
        self.assertIsNone(data["related_view_id"])
        self.assertEqual(view.cycle, self.cycle)
        self.assertEqual(view.taxlot.access_level_instance, self.org.root)
        self.assertIsNone(view.state.city)
        # only existing extra data columns are kept
        self.assertEqual(view.state.extra_data, {"zoning": "R1"})
        self.assertEqual((view.state.data_state, view.state.merge_state), (DATA_STATE_MATCHING, MERGE_STATE_NEW))
        self.assertEqual(TaxLotAuditLog.objects.get(state=view.state).record_type, AUDIT_USER_CREATE)

        # the new tax lot can be edited
        url = reverse("api:v3:taxlots-detail", args=[view.id]) + f"?organization_id={self.org.pk}"
        response = self.client.put(url, json.dumps({"state": {"city": "Denver"}}), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(TaxLotView.objects.get().state.city, "Denver")

    def test_create_ignores_protected_fields(self):
        other_user = User.objects.create_user(username="other@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "other")
        _, import_file = self.create_import_file(other_user, other_org)
        protected = {
            "id": 999,
            "organization": other_org.id,
            "import_file": import_file.id,
            "raw_access_level_instance": other_org.root.id,
            "data_state": 0,
            "merge_state": 0,
            "hash_object": "abc",
            "normalized_address": "abc",
            "derived_data": {"a": 1},
        }
        for inventory_type, view_model in (("properties", PropertyView), ("taxlots", TaxLotView)):
            with self.subTest(inventory_type=inventory_type):
                response = self.post(inventory_type, state={"address_line_1": "1 Main St", **protected})
                self.assertEqual(response.status_code, 201, response.content)
                state = view_model.objects.get().state
                self.assertNotEqual(state.id, 999)
                self.assertEqual(state.organization, self.org)
                self.assertIsNone(state.import_file)
                self.assertEqual((state.data_state, state.merge_state), (DATA_STATE_MATCHING, MERGE_STATE_NEW))
                self.assertNotIn("abc", (state.hash_object, state.normalized_address))
                self.assertEqual(state.derived_data, {})

    def test_create_keeps_location_decoded_from_ubid(self):
        for inventory_type, view_model in (("properties", PropertyView), ("taxlots", TaxLotView)):
            with self.subTest(inventory_type=inventory_type):
                response = self.post(inventory_type, state={"ubid": "849VQJH6+95J-51-58-42-50"})
                self.assertEqual(response.status_code, 201, response.content)
                state = view_model.objects.get().state
                self.assertIsNotNone(state.bounding_box)
                self.assertIsNotNone(state.centroid)
                self.assertIsNotNone(state.latitude)
                self.assertEqual(response.json()["view"]["state"]["latitude"], state.latitude)

    def test_create_together(self):
        for inventory_type, related_model in (("properties", TaxLotView), ("taxlots", PropertyView)):
            with self.subTest(inventory_type=inventory_type):
                TaxLotProperty.objects.all().delete()
                response = self.post(
                    inventory_type,
                    access_level_instance_id=self.child_level_instance.id,
                    state={"address_line_1": "1 Main St"},
                    related_state={"address_line_1": "2 Main St"},
                )
                self.assertEqual(response.status_code, 201, response.content)
                pair = TaxLotProperty.objects.get()
                self.assertEqual(pair.cycle, self.cycle)
                related_view = related_model.objects.get(pk=response.json()["related_view_id"])
                self.assertIn(related_view, (pair.property_view, pair.taxlot_view))
                self.assertEqual(related_view.state.address_line_1, "2 Main St")
                self.assertEqual(related_view.cycle, self.cycle)
                self.assertEqual(pair.property_view.property.access_level_instance, self.child_level_instance)
                self.assertEqual(pair.taxlot_view.taxlot.access_level_instance, self.child_level_instance)

    def test_create_together_is_all_or_nothing(self):
        valid = {"address_line_1": "1 Main St"}
        for inventory_type, invalid in (("properties", {"number_properties": "many"}), ("taxlots", {"year_built": "old"})):
            with self.subTest(inventory_type=inventory_type):
                response = self.post(inventory_type, state=valid, related_state=invalid)
                self.assert_rejected(response, 400)
                field = next(iter(invalid))
                self.assertTrue(response.json()["message"].startswith(f"Invalid related_state: {field}: A valid "), response.content)
                self.assert_rejected(self.post(inventory_type, state=valid, related_state=["a"]), 400, "Invalid related_state")

    def test_create_taxlot_rejects_invalid_input(self):
        self.column_factory.get_column("zoning", is_extra_data=True, table_name="TaxLotState")
        other_user = User.objects.create_user(username="other@demo.com", password="test_pass")
        other_org, _, _ = create_organization(other_user, "other")
        other_cycle = FakeCycleFactory(organization=other_org, user=other_user).get_cycle()
        state = {"address_line_1": "1 Main St"}
        for body, status_code, message in (
            ({"cycle_id": None, "state": state}, 400, "Missing required parameter cycle_id"),
            ({}, 400, "Missing required parameter state"),
            ({"state": []}, 400, "Invalid state"),
            ({"state": {"extra_data": ["a"]}}, 400, "Invalid state"),
            ({"state": {"taxlot_footprint": "POLYGON (("}}, 400, None),
            ({"state": {"taxlot_footprint": "POINT (1 1)"}}, 400, None),
            ({"state": {"taxlot_footprint": 123}}, 400, None),
            ({"state": {"extra_data": {"zoning": "R1\0"}}}, 400, None),
            ({"state": {"ubid": f"849VQJH6+95J-{'9' * 200}-1-1-1"}}, 400, None),
            ({"state": state, "related_state": {"gross_floor_area": 10**400}}, 400, None),
            ({"state": state, "cycle_id": float("inf")}, 400, "Invalid cycle_id"),
            ({"state": state, "access_level_instance_id": float("inf")}, 400, "Invalid access_level_instance_id"),
            ({"state": state, "cycle_id": "abc"}, 400, "Invalid cycle_id"),
            ({"state": state, "cycle_id": other_cycle.id}, 400, "Invalid cycle_id"),
            ({"state": state, "access_level_instance_id": "abc"}, 400, "Invalid access_level_instance_id"),
            ({"state": state, "access_level_instance_id": other_org.root.id}, 404, "No such resource."),
            (
                {"state": {**state, "organization_id": other_org.id}},
                400,
                "State organization_id does not match request organization_id",
            ),
        ):
            with self.subTest(body=body):
                self.assert_rejected(self.post("taxlots", **body), status_code, message)

    def test_create_taxlot_permissions(self):
        state = {"address_line_1": "1 Main St"}
        sibling = self.org.add_new_access_level_instance(self.org.root.id, "sibling")

        # child members can't create tax lots above or beside their own access level instance
        self.login_as_child_member()
        for ali in (self.org.root, sibling):
            self.assert_rejected(self.post("taxlots", state=state, access_level_instance_id=ali.id), 404)

        # viewers can't create tax lots
        viewer = User.objects.create_user(username="viewer@demo.com", password="test_pass")
        self.org.add_member(viewer, self.org.root.id, ROLE_VIEWER)
        self.client.login(username="viewer@demo.com", password="test_pass")
        self.assert_rejected(self.post("taxlots", state=state), 403)

        # nor can users of another organization
        outsider = User.objects.create_user(username="outsider@demo.com", password="test_pass")
        create_organization(outsider, "outside")
        self.client.login(username="outsider@demo.com", password="test_pass")
        self.assert_rejected(self.post("taxlots", state=state), 403)

        # child members create them in their own access level instance by default
        self.login_as_child_member()
        self.assertEqual(self.post("taxlots", state=state).status_code, 201)
        self.assertEqual(TaxLot.objects.get().access_level_instance, self.child_level_instance)

    def create_import_file(self, user, org):
        from seed.data_importer.models import ImportFile, ImportRecord

        record = ImportRecord.objects.create(owner=user, super_organization=org, access_level_instance=org.root)
        return record, ImportFile.objects.create(import_record=record)
