"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from collections import defaultdict
from datetime import datetime
from unittest import mock

import responses
from django.test import SimpleTestCase, override_settings
from django.urls import reverse_lazy

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.models import AccessLevelInstance, BBSalesforceConfig, Column, CycleGoal, Goal, GoalNote, HistoricalNote
from seed.models.goals import is_salesforce_id
from seed.test_helpers.fake import (
    FakeColumnFactory,
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
)
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.cache import set_cache_raw
from seed.utils.encrypt import encrypt_secret
from seed.utils.organizations import create_organization


class GoalViewTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.root_owner_user)
        self.column_factory = FakeColumnFactory(organization=self.org)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)

        # cycles
        self.cycle1 = self.cycle_factory.get_cycle(start=datetime(2001, 1, 1), end=datetime(2002, 1, 1))
        self.cycle2 = self.cycle_factory.get_cycle(start=datetime(2002, 1, 1), end=datetime(2003, 1, 1))
        self.cycle3 = self.cycle_factory.get_cycle(start=datetime(2003, 1, 1), end=datetime(2004, 1, 1))

        self.root_ali = self.org.root
        self.child_ali = AccessLevelInstance.objects.get_children(self.org.root).first()

        # columns
        extra_eui = Column.objects.create(
            table_name="PropertyState",
            column_name="extra_eui",
            organization=self.org,
            is_extra_data=True,
        )
        extra_area = Column.objects.create(
            table_name="PropertyState",
            column_name="extra_area",
            organization=self.org,
            is_extra_data=True,
        )

        # properties
        # property_details_{property}{cycle}
        property_details_11 = self.property_state_factory.get_details()
        property_details_11["source_eui"] = 1
        property_details_11["gross_floor_area"] = 2
        property_details_11["extra_data"] = {"extra_eui": "10", "extra_area": "20"}

        property_details_13 = self.property_state_factory.get_details()
        property_details_13["source_eui"] = 3
        property_details_13["source_eui_weather_normalized"] = 4
        property_details_13["gross_floor_area"] = 5
        property_details_13["extra_data"] = {"extra_eui": 20, "extra_area": 50}

        property_details_31 = self.property_state_factory.get_details()
        property_details_31["source_eui"] = 6
        property_details_31["gross_floor_area"] = 7
        property_details_31["extra_data"] = {"extra_eui": "abcd", "extra_area": "xyz"}

        property_details_33 = self.property_state_factory.get_details()
        property_details_33["source_eui"] = 8
        property_details_33["source_eui_weather_normalized"] = 9
        property_details_33["gross_floor_area"] = 10
        property_details_33["extra_data"] = {"extra_eui": 40, "extra_area": 100}

        self.property1 = self.property_factory.get_property(access_level_instance=self.child_ali)
        self.property2 = self.property_factory.get_property(access_level_instance=self.child_ali)
        self.property3 = self.property_factory.get_property(access_level_instance=self.child_ali)
        self.property4 = self.property_factory.get_property(access_level_instance=self.root_ali)

        self.state_11 = self.property_state_factory.get_property_state(**property_details_11)
        self.state_13 = self.property_state_factory.get_property_state(**property_details_13)
        self.state_2 = self.property_state_factory.get_property_state(**property_details_11)
        self.state_31 = self.property_state_factory.get_property_state(**property_details_31)
        self.state_33 = self.property_state_factory.get_property_state(**property_details_33)
        self.state_41 = self.property_state_factory.get_property_state(**property_details_33)

        self.view11 = self.property_view_factory.get_property_view(prprty=self.property1, state=self.state_11, cycle=self.cycle1)
        self.view13 = self.property_view_factory.get_property_view(prprty=self.property1, state=self.state_13, cycle=self.cycle3)
        self.view2 = self.property_view_factory.get_property_view(prprty=self.property2, state=self.state_2, cycle=self.cycle2)
        self.view31 = self.property_view_factory.get_property_view(prprty=self.property3, state=self.state_31, cycle=self.cycle1)
        self.view33 = self.property_view_factory.get_property_view(prprty=self.property3, state=self.state_33, cycle=self.cycle3)
        self.view41 = self.property_view_factory.get_property_view(prprty=self.property4, state=self.state_41, cycle=self.cycle1)

        self.root_goal = Goal.objects.create(
            organization=self.org,
            baseline_cycle=self.cycle1,
            access_level_instance=self.root_ali,
            eui_column1=Column.objects.get(organization=self.org.id, column_name="source_eui_weather_normalized"),
            eui_column2=Column.objects.get(organization=self.org.id, column_name="source_eui"),
            eui_column3=Column.objects.get(organization=self.org.id, column_name="site_eui"),
            area_column=Column.objects.get(organization=self.org.id, column_name="gross_floor_area"),
            target_percentage=20,
            name="root_goal",
        )
        self.root_cycle_goal = CycleGoal.objects.create(current_cycle=self.cycle3, goal=self.root_goal)

        self.child_goal = Goal.objects.create(
            organization=self.org,
            baseline_cycle=self.cycle1,
            access_level_instance=self.child_ali,
            eui_column1=Column.objects.get(organization=self.org.id, column_name="source_eui_weather_normalized"),
            eui_column2=Column.objects.get(organization=self.org.id, column_name="source_eui"),
            eui_column3=None,
            area_column=Column.objects.get(organization=self.org.id, column_name="gross_floor_area"),
            target_percentage=20,
            name="child_goal",
        )
        self.child_cycle_goal = CycleGoal.objects.create(current_cycle=self.cycle3, goal=self.child_goal)

        self.child_goal_extra = Goal.objects.create(
            organization=self.org,
            baseline_cycle=self.cycle1,
            access_level_instance=self.child_ali,
            eui_column1=extra_eui,
            eui_column2=None,
            eui_column3=None,
            area_column=extra_area,
            target_percentage=20,
            name="child_goal_extra",
        )
        self.child_cycle_goal_extra = CycleGoal.objects.create(current_cycle=self.cycle3, goal=self.child_goal_extra)

        user2_details = {
            "username": "test_user2@demo.com",
            "password": "test_pass2",
            "email": "test_user2@demo.com",
        }
        self.user2 = User.objects.create_superuser(**user2_details)
        self.org2, _, _ = create_organization(self.user2, "org2")

    def _create_org2_goal(self):
        """Create a goal, with a cycle goal and a property view, below the root of another organization"""
        self.org2.access_level_names = ["root", "child"]
        self.org2.save()
        org2_child_ali = self.org2.add_new_access_level_instance(self.org2.root.id, "org2 child")
        org2_cycle = FakeCycleFactory(organization=self.org2, user=self.user2).get_cycle(
            start=datetime(2001, 1, 1), end=datetime(2002, 1, 1)
        )
        org2_goal = Goal.objects.create(
            organization=self.org2,
            baseline_cycle=org2_cycle,
            access_level_instance=org2_child_ali,
            eui_column1=Column.objects.get(organization=self.org2.id, column_name="source_eui"),
            area_column=Column.objects.get(organization=self.org2.id, column_name="gross_floor_area"),
            target_percentage=20,
            name="org2_goal",
        )
        org2_cycle_goal = CycleGoal.objects.create(current_cycle=org2_cycle, goal=org2_goal)
        org2_property = FakePropertyFactory(organization=self.org2).get_property(access_level_instance=org2_child_ali)
        org2_view = FakePropertyViewFactory(organization=self.org2).get_property_view(prprty=org2_property, cycle=org2_cycle)
        return org2_goal, org2_cycle_goal, org2_view

    def test_goal_properties_are_scoped_to_organization(self):
        # access level nested set bounds overlap across organizations, so they alone don't scope a goal's properties
        _, org2_cycle_goal, org2_view = self._create_org2_goal()
        assert self.root_goal.access_level_instance.lft <= org2_view.property.access_level_instance.lft
        assert org2_view.property.access_level_instance.rgt <= self.root_goal.access_level_instance.rgt

        assert self.root_goal.properties().exists()
        assert not self.root_goal.properties().filter(pk=org2_view.property_id).exists()
        assert org2_cycle_goal.goal.properties().filter(pk=org2_view.property_id).exists()

    def test_goal_list(self):
        url = reverse_lazy("api:v3:goals-list") + "?organization_id=" + str(self.org.id)
        self.login_as_root_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200
        assert len(response.json()["goals"]) == 3

        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200
        assert len(response.json()["goals"]) == 2

    def test_goal_retrieve(self):
        self.login_as_child_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200
        goal = response.json()["goal"]
        assert goal["id"] == self.child_goal.id

        url = reverse_lazy("api:v3:goals-detail", args=[999]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404
        assert response.json()["message"] == "No such resource."

        url = reverse_lazy("api:v3:goals-detail", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404
        assert response.json()["message"] == "No such resource."

    def test_goal_destroy(self):
        goal_count = Goal.objects.count()

        # invalid permission
        self.login_as_child_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 403
        assert Goal.objects.count() == goal_count

        url = reverse_lazy("api:v3:goals-detail", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 403
        assert Goal.objects.count() == goal_count

        # valid
        self.login_as_root_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 204
        assert Goal.objects.count() == goal_count - 1

    def test_goal_create(self):
        goal_count = Goal.objects.count()
        url = reverse_lazy("api:v3:goals-list") + "?organization_id=" + str(self.org.id)
        goal_columns = [
            "placeholder",
            Column.objects.get(organization=self.org.id, column_name="source_eui_weather_normalized").id,
            Column.objects.get(organization=self.org.id, column_name="source_eui").id,
            Column.objects.get(organization=self.org.id, column_name="site_eui").id,
            Column.objects.get(organization=self.org.id, column_name="gross_floor_area").id,
        ]

        def reset_goal_data(name):
            return {
                "organization": self.org.id,
                "baseline_cycle": self.cycle1.id,
                "current_cycle": self.cycle3.id,
                "access_level_instance": self.child_ali.id,
                "eui_column1": goal_columns[1],
                "eui_column2": goal_columns[2],
                "eui_column3": goal_columns[3],
                "area_column": goal_columns[4],
                "target_percentage": 20,
                "name": name,
            }

        goal_data = reset_goal_data("child_goal 2")

        # leaves have invalid permissions
        self.login_as_child_member()
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 403
        assert Goal.objects.count() == goal_count

        goal_data["access_level_instance"] = self.root_ali.id
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 403
        assert Goal.objects.count() == goal_count

        self.login_as_root_member()
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 201
        assert Goal.objects.count() == goal_count + 1

        goal_count = Goal.objects.count()

        # invalid data
        goal_data["access_level_instance"] = self.child_ali.id
        goal_data["baseline_cycle"] = 9999
        goal_data["eui_column1"] = 9998
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400
        errors = response.json()
        assert errors["baseline_cycle"] == ['Invalid pk "9999" - object does not exist.']
        assert errors["eui_column1"] == ['Invalid pk "9998" - object does not exist.']
        assert Goal.objects.count() == goal_count

        # name must be unique within organization
        goal_data = reset_goal_data("child_goal 2")
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400
        errors = response.json()
        assert errors["non_field_errors"] == ["The fields organization, name must make a unique set."]

        # cycles must be unique
        # Note: I don't think this is true anymore
        # goal_data = reset_goal_data("child_goal 3")
        # goal_data["current_cycle"] = self.cycle1.id
        # response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        # assert response.status_code == 400
        # assert response.json()["non_field_errors"] == ["Cycles must be unique."]

        # columns must be unique
        goal_data = reset_goal_data("child_goal 3")
        goal_data["eui_column2"] = goal_columns[1]
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400
        assert response.json()["non_field_errors"] == ["Columns must be unique."]

        # missing data
        goal_data = reset_goal_data("")
        goal_data.pop("name")
        goal_data.pop("baseline_cycle")
        goal_data.pop("eui_column1")
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400
        errors = response.json()
        assert errors["name"] == ["This field is required."]
        assert errors["baseline_cycle"] == ["This field is required."]
        assert errors["eui_column1"] == ["This field is required."]

        # column2 and 3 are optional
        goal_data = reset_goal_data("child_goal 3")
        goal_data["eui_column2"] = None
        goal_data["eui_column3"] = None
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 201
        assert response.json()["eui_column1"] == goal_columns[1]
        assert response.json()["eui_column2"] is None
        assert response.json()["eui_column3"] is None
        assert Goal.objects.count() == goal_count + 1

        # incorrect org
        goal_data = reset_goal_data("wrong org goal")
        goal_data["organization"] = self.org2.id
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.json()["non_field_errors"] == ["Organization mismatch."]

        # columns of another org
        goal_data = reset_goal_data("other org column goal")
        goal_data["eui_column1"] = Column.objects.get(organization=self.org2.id, column_name="source_eui").id
        response = self.client.post(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400
        assert response.json()["non_field_errors"] == ["Organization mismatch."]

    def test_cycle_goal_create(self):
        cycle_goal_count = CycleGoal.objects.count()
        goal_note_count = GoalNote.objects.count()
        url = reverse_lazy("api:v3:goal-cycles-list", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        cycle_goal_data = {"current_cycle": self.cycle3.id}

        # leaves have invalid permissions
        self.login_as_child_member()
        response = self.client.post(url, data=json.dumps(cycle_goal_data), content_type="application/json")
        assert response.status_code == 403
        assert CycleGoal.objects.count() == cycle_goal_count

        # login correctly
        self.login_as_root_member()
        response = self.client.post(url, data=json.dumps(cycle_goal_data), content_type="application/json")
        assert response.status_code == 201

        assert CycleGoal.objects.count() == cycle_goal_count + 1
        assert GoalNote.objects.count() == goal_note_count  # goal notes are 1 per goal/property combo (not one per cycle goal)

        # cycles of another organization are rejected, on create and update
        _, org2_cycle_goal, _ = self._create_org2_goal()
        org2_cycle_data = json.dumps({"current_cycle": org2_cycle_goal.current_cycle_id})
        response = self.client.post(url, data=org2_cycle_data, content_type="application/json")
        assert response.status_code == 400
        assert not CycleGoal.objects.filter(goal=self.root_goal, current_cycle=org2_cycle_goal.current_cycle).exists()

        cycle_goal = CycleGoal.objects.filter(goal=self.root_goal).last()
        detail_url = (
            reverse_lazy("api:v3:goal-cycles-detail", args=[self.root_goal.id, cycle_goal.id]) + "?organization_id=" + str(self.org.id)
        )
        response = self.client.put(detail_url, data=org2_cycle_data, content_type="application/json")
        assert response.status_code == 400
        cycle_goal.refresh_from_db()
        assert cycle_goal.current_cycle_id != org2_cycle_goal.current_cycle_id

    def test_goal_update(self):
        original_goal = Goal.objects.get(id=self.child_goal.id)

        # invalid permission
        self.login_as_child_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        goal_data = {
            "baseline_cycle": self.cycle2.id,
            "target_percentage": 99,
        }
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 403

        # valid permissions
        self.login_as_root_member()
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["target_percentage"] == 99
        assert response.json()["baseline_cycle"] == self.cycle2.id
        assert response.json()["eui_column1"] == original_goal.eui_column1.id

        goal_data = {"baseline_cycle": self.cycle1.id}
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")

        # unexpected fields are ignored
        goal_data = {"name": "child_goal y", "baseline_cycle": self.cycle2.id, "unexpected": "invalid"}
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.json()["name"] == "child_goal y"
        assert response.json()["baseline_cycle"] == self.cycle2.id
        assert response.json()["eui_column1"] == original_goal.eui_column1.id
        assert "extra_data" not in response.json()

        # invalid data
        goal_data = {
            "eui_column1": -1,
            "baseline_cycle": -1,
            "target_percentage": -1,
        }
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        errors = response.json()["errors"]
        assert errors["eui_column1"] == ['Invalid pk "-1" - object does not exist.']
        assert errors["baseline_cycle"] == ['Invalid pk "-1" - object does not exist.']

    def test_goal_update_rejects_a_body_that_is_not_an_object(self):
        self.login_as_root_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        for body in ([], "goal"):
            response = self.client.put(url, data=json.dumps(body), content_type="application/json")
            assert response.status_code == 400, body

    def test_partner_approval_always_stores_user(self):
        """Partner approval must always record the approving user — never null."""
        from seed.lib.superperms.orgs.models import OrganizationUser

        self.login_as_root_member()
        url = reverse_lazy("api:v3:goals-detail", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        org_user = OrganizationUser.objects.get(user=self.root_member_user, organization=self.org)

        # Approve with the org user ID
        goal_data = {
            "partner_note_approval": True,
            "partner_note_approval_user": org_user.id,
        }
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 200
        goal = response.json()
        assert goal["partner_note_approval"] is True
        assert goal["partner_note_approval_user"] == org_user.id, "Approval user must be recorded when approving"
        assert "partner_note_approval_user_name" in goal, "Serializer must include partner_note_approval_user_name"
        assert goal["partner_note_approval_user_name"], "partner_note_approval_user_name must be non-empty"

        # Clear approval — user reference should be nulled out
        goal_data = {
            "partner_note_approval": False,
            "partner_note_approval_user": None,
        }
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 200
        goal = response.json()
        assert goal["partner_note_approval"] is False
        assert goal["partner_note_approval_user"] is None

        # Approving without a user should be rejected
        goal_data = {
            "partner_note_approval": True,
            "partner_note_approval_user": None,
        }
        response = self.client.put(url, data=json.dumps(goal_data), content_type="application/json")
        assert response.status_code == 400, "Approving without a user should be rejected"

    def test_goal_note_update(self):
        goal_note = GoalNote.objects.get(goal_id=self.root_cycle_goal.goal.id, property_id=self.property4)
        assert goal_note.question is None
        assert goal_note.resolution is None

        goal_note_data = {
            "question": "Do you have data to report?",
            "resolution": "updated res",
        }
        url = (
            reverse_lazy("api:v3:property-goal-notes-detail", args=[self.property4.id, goal_note.id])
            + "?organization_id="
            + str(self.org.id)
        )
        self.login_as_child_member()
        response = self.client.put(url, data=json.dumps(goal_note_data), content_type="application/json")
        assert response.status_code == 404

        self.login_as_root_member()
        response = self.client.put(url, data=json.dumps(goal_note_data), content_type="application/json")
        assert response.status_code == 200
        response_goal = response.json()
        assert response_goal["question"] == "Do you have data to report?"
        assert response_goal["resolution"] == "updated res"

        # reset goal note
        goal_note_data = {
            "question": None,
            "resolution": None,
        }
        response = self.client.put(url, data=json.dumps(goal_note_data), content_type="application/json")
        assert response.status_code == 200
        response_goal = response.json()
        assert response_goal["question"] is None
        assert response_goal["resolution"] is None

        # child user can only update resolution
        self.login_as_child_member()
        goal_note = GoalNote.objects.get(goal_id=self.child_cycle_goal.goal.id, property_id=self.property1)
        goal_note_data = {
            "question": "Do you have data to report?",
            "resolution": "updated res",
            "passed_checks": True,
            "new_or_acquired": True,
        }
        url = (
            reverse_lazy("api:v3:property-goal-notes-detail", args=[self.property1.id, goal_note.id])
            + "?organization_id="
            + str(self.org.id)
        )
        response = self.client.put(url, data=json.dumps(goal_note_data), content_type="application/json")
        assert response.status_code == 200
        response_goal = response.json()
        assert response_goal["question"] is None
        assert response_goal["resolution"] == "updated res"
        assert response_goal["passed_checks"] is False
        assert response_goal["new_or_acquired"] is False

    def test_historical_note_update(self):
        self.login_as_child_member()
        assert self.property1.historical_note.text == ""
        url = (
            reverse_lazy("api:v3:property-historical-notes-detail", args=[self.property1.id, self.property1.historical_note.id])
            + "?organization_id="
            + str(self.org.id)
        )
        data = {"property": self.property1.id, "text": "updated text"}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["text"] == "updated text"
        assert HistoricalNote.objects.get(property=self.property1).text == "updated text"

    def test_historical_note_update_is_scoped_to_property(self):
        _, _, org2_view = self._create_org2_goal()
        self.login_as_child_member()

        # notes of other properties can't be updated through an accessible property
        for historical_note in [self.property4.historical_note, org2_view.property.historical_note]:
            url = (
                reverse_lazy("api:v3:property-historical-notes-detail", args=[self.property1.id, historical_note.id])
                + "?organization_id="
                + str(self.org.id)
            )
            data = {"property": historical_note.property_id, "text": "updated text"}
            response = self.client.put(url, data=json.dumps(data), content_type="application/json")
            assert response.status_code == 404
            historical_note.refresh_from_db()
            assert historical_note.text == ""

    def test_goal_access_ignores_body_access_level_instance(self):
        org2_goal, _, _ = self._create_org2_goal()
        self.login_as_root_member()

        # a goal of another organization can't be deleted by sending an accessible access level instance
        url = reverse_lazy("api:v3:goals-detail", args=[org2_goal.id]) + "?organization_id=" + str(self.org.id)
        data = {"access_level_instance": self.root_ali.id}
        response = self.client.delete(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 404
        assert Goal.objects.filter(pk=org2_goal.id).exists()

        # a goal can't be moved to an access level instance outside of the user's (here, in another organization)
        url = reverse_lazy("api:v3:goals-detail", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        data = {
            "organization": self.org2.id,
            "baseline_cycle": org2_goal.baseline_cycle_id,
            "access_level_instance": org2_goal.access_level_instance_id,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 404
        assert Goal.objects.get(pk=self.child_goal.id).organization_id == self.org.id

    def test_cycle_goal_access_is_scoped_to_goal(self):
        _, org2_cycle_goal, _ = self._create_org2_goal()

        def detail_url(goal, cycle_goal):
            return reverse_lazy("api:v3:goal-cycles-detail", args=[goal.id, cycle_goal.id]) + "?organization_id=" + str(self.org.id)

        cycle_goal_data = json.dumps({"current_cycle": self.cycle2.id})

        # cycle goals of other goals (here, in another organization) can't be reached through an accessible goal
        self.login_as_root_member()
        url = detail_url(self.root_goal, org2_cycle_goal)
        assert self.client.get(url).status_code == 404
        assert self.client.put(url, data=cycle_goal_data, content_type="application/json").status_code == 404
        assert self.client.delete(url).status_code == 404
        org2_cycle_goal.refresh_from_db()
        assert org2_cycle_goal.current_cycle != self.cycle2

        # cycle goals of goals outside of the user's access level instance are inaccessible
        self.login_as_child_member()
        url = detail_url(self.root_goal, self.root_cycle_goal)
        assert self.client.get(url).status_code == 404
        assert self.client.put(url, data=cycle_goal_data, content_type="application/json").status_code == 403
        self.root_cycle_goal.refresh_from_db()
        assert self.root_cycle_goal.current_cycle == self.cycle3

        # valid
        self.login_as_root_member()
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.json()["id"] == self.root_cycle_goal.id
        response = self.client.put(url, data=cycle_goal_data, content_type="application/json")
        assert response.status_code == 200
        assert response.json()["current_cycle"]["id"] == self.cycle2.id

    def test_goal_data_is_scoped_to_user_access(self):
        _, org2_cycle_goal, _ = self._create_org2_goal()
        self.login_as_child_member()
        path = reverse_lazy("api:v3:goal-cycles-data", args=[self.child_goal.id, self.child_cycle_goal.id])
        url = path + "?organization_id=" + str(self.org.id)
        data = {
            "goal_id": self.child_goal.id,
            "page": 1,
            "per_page": 50,
            "baseline_first": True,
            "access_level_instance_id": self.child_ali.id,
            "related_model_sort": False,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200

        # properties above the user's access level instance can't be requested
        response = self.client.put(
            url, data=json.dumps({**data, "access_level_instance_id": self.root_ali.id}), content_type="application/json"
        )
        assert response.status_code == 404

        # cycle goals of other goals (here, in another organization) can't be reached through an accessible goal
        path = reverse_lazy("api:v3:goal-cycles-data", args=[self.child_goal.id, org2_cycle_goal.id])
        url = path + "?organization_id=" + str(self.org.id)
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 404

    def test_bulk_update_goal_notes_is_scoped_to_user_access(self):
        _, _, org2_view = self._create_org2_goal()
        url = reverse_lazy("api:v3:goals-bulk-update-goal-notes", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)

        # goals outside of the user's access level instance can't be updated
        self.login_as_child_member()
        data = {"property_view_ids": [self.view11.id], "data": {"resolution": "child res"}}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 404
        assert GoalNote.objects.get(goal=self.root_goal, property=self.property1).resolution is None

        # properties of other organizations are ignored
        self.login_as_root_member()
        data = {"property_view_ids": [self.view11.id, org2_view.id], "data": {"historical_note": "updated", "resolution": "root res"}}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["message"] == "Updated 1 properties"
        assert GoalNote.objects.get(goal=self.root_goal, property=self.property1).resolution == "root res"
        assert HistoricalNote.objects.get(property=self.property1).text == "updated"
        assert HistoricalNote.objects.get(property=org2_view.property).text == ""

        # nothing to update
        data = {"property_view_ids": [self.view11.id]}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["message"] == "Updated 0 properties"

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    def test_salesforce_updates_require_write_access(self):
        viewer_details = {"username": "root_viewer@demo.com", "password": "test_pass"}
        self.org.add_member(User.objects.create_user(**viewer_details), self.org.root.id, ROLE_VIEWER)

        for action, data in [
            ("update-salesforce-current", {"cycle_goal_id": self.root_cycle_goal.id}),
            ("update-salesforce-historical", {"cycle_goal_ids": [self.root_cycle_goal.id]}),
        ]:
            for goal, login in [
                (self.root_goal, lambda: self.client.login(**viewer_details)),
                (self.child_goal, self.login_as_child_member),
            ]:
                login()
                url = reverse_lazy(f"api:v3:goals-{action}", args=[goal.id]) + "?organization_id=" + str(self.org.id)
                response = self.client.put(url, data=json.dumps(data), content_type="application/json")
                assert response.status_code == 403

            # valid (the organization has no Salesforce connection to update)
            self.login_as_root_member()
            url = reverse_lazy(f"api:v3:goals-{action}", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
            response = self.client.put(url, data=json.dumps(data), content_type="application/json")
            assert response.status_code == 200
            assert response.json()["response"] == "Org has no portfolio Salesforce connection."

    def test_goal_note_fields_are_restricted(self):
        org2_goal, _, org2_view = self._create_org2_goal()
        goal_note = GoalNote.objects.get(goal=self.root_goal, property=self.property1)
        self.login_as_root_member()

        # a goal note can't be moved to another goal or property (here, in another organization)
        url = (
            reverse_lazy("api:v3:property-goal-notes-detail", args=[self.property1.id, goal_note.id])
            + "?organization_id="
            + str(self.org.id)
        )
        data = {"goal": org2_goal.id, "property": org2_view.property_id, "resolution": "single res"}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["resolution"] == "single res"
        goal_note.refresh_from_db()
        assert (goal_note.goal_id, goal_note.property_id) == (self.root_goal.id, self.property1.id)

        # nor through the bulk update, which ignores fields other than the goal note's editable ones
        url = reverse_lazy("api:v3:goals-bulk-update-goal-notes", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)
        data = {
            "property_view_ids": [self.view11.id],
            "data": {"goal_id": org2_goal.id, "property_id": org2_view.property_id, "unknown": 1, "resolution": "bulk res"},
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        assert response.json()["message"] == "Updated 1 properties"
        goal_note.refresh_from_db()
        assert (goal_note.goal_id, goal_note.property_id, goal_note.resolution) == (self.root_goal.id, self.property1.id, "bulk res")
        assert not GoalNote.objects.filter(goal=org2_goal).exists()

    def test_cycle_goal_list(self):
        viewer_details = {"username": "root_viewer@demo.com", "password": "test_pass"}
        self.org.add_member(User.objects.create_user(**viewer_details), self.org.root.id, ROLE_VIEWER)
        url = reverse_lazy("api:v3:goal-cycles-list", args=[self.root_goal.id]) + "?organization_id=" + str(self.org.id)

        # cycle goals of goals outside of the user's access level instance are inaccessible
        self.login_as_child_member()
        assert self.client.get(url).status_code == 404

        # viewers may list cycle goals, as they may read the goal's other data
        self.client.login(**viewer_details)
        response = self.client.get(url)
        assert response.status_code == 200
        assert [cycle_goal["id"] for cycle_goal in response.json()["cycle_goals"]] == [self.root_cycle_goal.id]

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    @mock.patch("seed.views.v3.goals.Salesforce")
    def test_salesforce_update_uses_org_salesforce_url(self, mock_salesforce):
        salesforce_url = "https://example.my.salesforce.com/services"
        BBSalesforceConfig.objects.create(
            organization=self.org, salesforce_url=salesforce_url, client_id="id", client_secret=encrypt_secret("secret")
        )
        set_cache_raw(f"access_token_{self.org.id}", "example_token")
        self.child_goal.salesforce_goal_id = "a0C5f000002XyZwEAB"
        self.child_goal.save()
        self.child_cycle_goal.salesforce_annual_report_id = "a0B5f000001AbCdEAF"
        self.child_cycle_goal.save()
        self.child_goal.goalnote_set.update(passed_checks=True)

        self.login_as_root_member()
        url = reverse_lazy("api:v3:goals-update-salesforce-current", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.put(url, data=json.dumps({"cycle_goal_id": self.child_cycle_goal.id}), content_type="application/json")
        assert response.status_code == 200
        mock_salesforce.assert_called_once_with(instance_url=salesforce_url, session_id="example_token")
        update_args = mock_salesforce.return_value.Annual_Report__c.update.call_args.args
        assert update_args[0] == "a0B5f000001AbCdEAF"
        assert update_args[1]["BB_Portfolio_Average_EUI__c"] == 7
        assert mock_salesforce.return_value.Goal__c.update.call_args.args[0] == "a0C5f000002XyZwEAB"

        mock_salesforce.reset_mock()
        url = reverse_lazy("api:v3:goals-update-salesforce-historical", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
        data = {"cycle_goal_ids": [self.child_cycle_goal.id]}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        mock_salesforce.assert_called_once_with(instance_url=salesforce_url, session_id="example_token")
        mock_salesforce.return_value.Annual_Report__c.update.assert_called_once()

    def test_salesforce_ids_must_be_salesforce_ids(self):
        self.login_as_root_member()
        org_query = "?organization_id=" + str(self.org.id)
        goal_url = reverse_lazy("api:v3:goals-detail", args=[self.root_goal.id]) + org_query
        cycle_goals_url = reverse_lazy("api:v3:goal-cycles-list", args=[self.root_goal.id]) + org_query
        cycle_goal_url = reverse_lazy("api:v3:goal-cycles-detail", args=[self.root_goal.id, self.root_cycle_goal.id]) + org_query
        cycle_goal_count = CycleGoal.objects.count()

        def send(method, url, data):
            return getattr(self.client, method)(url, data=json.dumps(data), content_type="application/json")

        # Salesforce decodes "%2F" in an API path before it resolves "..", and the IDs are put into SOQL too
        for invalid_id in ("..%2F..%2Flimits", "../../limits", "a0B5f000001AbCd' OR Id != '", "a0B5f000001AbCdE"):
            for field in ("salesforce_partner_id", "salesforce_goal_id"):
                response = send("put", goal_url, {field: invalid_id})
                assert response.status_code == 400
                assert response.json()["errors"][field] == ["Must be a Salesforce record ID of 15 or 18 letters and digits."]

            data = {"current_cycle": self.cycle2.id, "salesforce_annual_report_id": invalid_id}
            response = send("post", cycle_goals_url, data)
            assert response.status_code == 400
            assert response.json()["message"] == "Invalid Salesforce annual report ID."
            assert send("put", cycle_goal_url, data).status_code == 400

        self.root_goal.refresh_from_db()
        self.root_cycle_goal.refresh_from_db()
        assert (self.root_goal.salesforce_partner_id, self.root_goal.salesforce_goal_id) == (None, None)
        assert self.root_cycle_goal.salesforce_annual_report_id is None
        assert CycleGoal.objects.count() == cycle_goal_count

        # 15- and 18-character IDs are saved, and nulls unlink the records
        for salesforce_id in ("0015f000003PqRs", "0015f000003PqRsAAK", None):
            response = send("put", goal_url, {"salesforce_partner_id": salesforce_id, "salesforce_goal_id": salesforce_id})
            assert response.status_code == 200
            assert (response.json()["salesforce_partner_id"], response.json()["salesforce_goal_id"]) == (salesforce_id, salesforce_id)

            data = {"current_cycle": self.cycle2.id, "salesforce_annual_report_id": salesforce_id}
            response = send("post", cycle_goals_url, data)
            assert response.status_code == 201
            assert response.json()["salesforce_annual_report_id"] == salesforce_id
            response = send("put", cycle_goal_url, data)
            assert response.status_code == 200
            assert response.json()["salesforce_annual_report_id"] == salesforce_id

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    @mock.patch("seed.views.v3.goals.Salesforce")
    def test_salesforce_updates_refuse_ids_saved_before_validation(self, mock_salesforce):
        BBSalesforceConfig.objects.create(
            organization=self.org,
            salesforce_url="https://example.my.salesforce.com/services",
            client_id="id",
            client_secret=encrypt_secret("secret"),
        )
        # saved without the serializer, like IDs saved before they were validated
        self.child_goal.salesforce_goal_id = "a0C5f000002XyZwEAB"
        self.child_goal.save()
        self.child_cycle_goal.salesforce_annual_report_id = "..%2F..%2Flimits"
        self.child_cycle_goal.save()
        invalid_report_id = {
            "status": "error",
            "message": f"CycleGoal {self.child_cycle_goal.id} has an invalid Salesforce annual report ID.",
        }

        self.login_as_root_member()
        org_query = "?organization_id=" + str(self.org.id)
        current_url = reverse_lazy("api:v3:goals-update-salesforce-current", args=[self.child_goal.id]) + org_query
        historical_url = reverse_lazy("api:v3:goals-update-salesforce-historical", args=[self.child_goal.id]) + org_query
        current_data = json.dumps({"cycle_goal_id": self.child_cycle_goal.id})
        response = self.client.put(current_url, data=current_data, content_type="application/json")
        assert response.json() == invalid_report_id
        historical_data = json.dumps({"cycle_goal_ids": [self.child_cycle_goal.id]})
        response = self.client.put(historical_url, data=historical_data, content_type="application/json")
        assert response.json() == invalid_report_id

        # the goal's ID is checked too, before anything is updated
        self.child_cycle_goal.salesforce_annual_report_id = "a0B5f000001AbCdEAF"
        self.child_cycle_goal.save()
        self.child_goal.salesforce_goal_id = "..%2F..%2Fcomposite%2Fsobjects"
        self.child_goal.save()
        response = self.client.put(current_url, data=current_data, content_type="application/json")
        assert response.json() == {"status": "error", "message": f"Goal {self.child_goal.id} has no valid Salesforce goal ID."}
        mock_salesforce.assert_not_called()

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    @responses.activate
    def test_salesforce_updates_refuse_redirects(self):
        # Set Up - Salesforce's APIs don't redirect, but e.g. an Apex REST handler in an attacker's org could
        BBSalesforceConfig.objects.create(
            organization=self.org,
            salesforce_url="https://example.my.salesforce.com/services",
            client_id="id",
            client_secret=encrypt_secret("secret"),
        )
        set_cache_raw(f"access_token_{self.org.id}", "example_token")
        self.child_goal.salesforce_goal_id = "a0C5f000002XyZwEAB"
        self.child_goal.save()
        self.child_cycle_goal.salesforce_annual_report_id = "a0B5f000001AbCdEAF"
        self.child_cycle_goal.save()
        self.child_goal.goalnote_set.update(passed_checks=True)
        record_url = "https://example.my.salesforce.com/services/data/v59.0/sobjects/Annual_Report__c/a0B5f000001AbCdEAF"
        redirect = responses.add(responses.PATCH, record_url, status=307, headers={"Location": "http://169.254.169.254/"})
        internal_host = responses.add(responses.PATCH, "http://169.254.169.254/", status=204)
        self.login_as_root_member()

        for requests_sent, (endpoint, data) in enumerate(
            [
                ("update-salesforce-current", {"cycle_goal_id": self.child_cycle_goal.id}),
                ("update-salesforce-historical", {"cycle_goal_ids": [self.child_cycle_goal.id]}),
            ],
            start=1,
        ):
            with self.subTest(endpoint=endpoint):
                # Action
                url = reverse_lazy(f"api:v3:goals-{endpoint}", args=[self.child_goal.id]) + "?organization_id=" + str(self.org.id)
                response = self.client.put(url, data=json.dumps(data), content_type="application/json")

                # Assertion - the redirect isn't followed
                assert response.status_code == 500
                assert redirect.call_count == requests_sent
                assert internal_host.call_count == 0

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    @mock.patch("seed.views.v3.goals.requests.get")
    def test_salesforce_summaries_only_query_salesforce_ids(self, mock_get):
        BBSalesforceConfig.objects.create(
            organization=self.org,
            salesforce_url="https://example.my.salesforce.com/services",
            client_id="id",
            client_secret=encrypt_secret("secret"),
        )
        annual_report = defaultdict(lambda: None, BB_Goal__r=defaultdict(lambda: None))
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.side_effect = [{"records": []}, {"records": [annual_report]}]
        self.root_cycle_goal.salesforce_annual_report_id = "a0B5f000001AbCdEAF"
        self.root_cycle_goal.save()
        # saved without the serializer, like IDs saved before they were validated
        injected_cycle_goal = CycleGoal.objects.create(
            current_cycle=self.cycle2, goal=self.root_goal, salesforce_annual_report_id="x') OR (Id != 'x"
        )

        self.login_as_root_member()
        org_query = "?organization_id=" + str(self.org.id)
        url = reverse_lazy("api:v3:goals-salesforce-summary", args=[self.root_goal.id]) + org_query
        assert self.client.get(url).status_code == 200
        cycle_goal_url = (
            reverse_lazy("api:v3:goal-cycles-salesforce-summary", args=[self.root_goal.id, self.root_cycle_goal.id]) + org_query
        )
        assert self.client.get(cycle_goal_url).status_code == 200
        queries = [call.kwargs["params"]["q"] for call in mock_get.call_args_list]
        assert queries[0].endswith("FROM Annual_Report__c WHERE Id IN ('a0B5f000001AbCdEAF')")
        assert queries[1].endswith("FROM Annual_Report__c WHERE Id = 'a0B5f000001AbCdEAF'")
        assert all(call.kwargs["allow_redirects"] is False for call in mock_get.call_args_list)

        # with no valid IDs, there's nothing to query
        mock_get.reset_mock()
        self.root_cycle_goal.salesforce_annual_report_id = None
        self.root_cycle_goal.save()
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.json()[self.cycle2.name]["salesforce"] == {}
        mock_get.assert_not_called()

        # nor is a cycle goal's own annual report queried with an invalid ID
        url = reverse_lazy("api:v3:goal-cycles-salesforce-summary", args=[self.root_goal.id, injected_cycle_goal.id]) + org_query
        response = self.client.get(url)
        assert response.json() == {"status": "error", "message": "Invalid Salesforce annual report ID."}
        mock_get.assert_not_called()

    def test_portfolio_summary(self):
        self.login_as_child_member()
        url = (
            reverse_lazy("api:v3:goal-cycles-portfolio-summary", args=[self.root_goal.id, self.root_cycle_goal.id])
            + "?organization_id="
            + str(self.org.id)
        )
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404
        assert response.json()["message"] == "No such resource."

        url = (
            reverse_lazy("api:v3:goal-cycles-portfolio-summary", args=[self.child_goal.id, self.child_cycle_goal.id])
            + "?organization_id="
            + str(self.org.id)
        )
        response = self.client.get(url, content_type="application/json")
        summary = response.json()
        # only properties with passed_checks and not new_or_acquired are included in calc
        exp_summary = {
            "baseline_cycle_name": "2001 Annual",
            "baseline_total_kbtu": None,
            "baseline_total_sqft": None,
            "baseline_weighted_eui": None,
            "current_cycle_name": "2003 Annual",
            "current_total_kbtu": None,
            "current_total_sqft": None,
            "current_weighted_eui": None,
            "eui_change": None,
            "passing_committed": None,
            "passing_shared": None,
            "shared_sqft": 15,
            "sqft_change": None,
            "total_new_or_acquired": 0,
            "total_passing": 0,
            "total_properties": 2,
        }
        assert summary == exp_summary

        for goalnote in self.child_cycle_goal.goal.goalnote_set.all():
            goalnote.passed_checks = True
            goalnote.save()

        response = self.client.get(url, content_type="application/json")
        summary = response.json()

        exp_summary = {
            "baseline_cycle_name": "2001 Annual",
            "baseline_total_kbtu": 44,
            "baseline_total_sqft": 9,
            "baseline_weighted_eui": 4,
            "current_cycle_name": "2003 Annual",
            "current_total_kbtu": 110,
            "current_total_sqft": 15,
            "current_weighted_eui": 7,
            "eui_change": -75,
            "passing_committed": None,
            "passing_shared": 100,
            "shared_sqft": 15,
            "sqft_change": 40,
            "total_new_or_acquired": 0,
            "total_passing": 3,  # this was set to 2 before. this cycle must have 3 properties
            "total_properties": 2,
        }

        assert summary == exp_summary

        # with extra data
        for goalnote in self.child_cycle_goal_extra.goal.goalnote_set.all():
            goalnote.passed_checks = True
            goalnote.save()

        url = (
            reverse_lazy("api:v3:goal-cycles-portfolio-summary", args=[self.child_goal_extra.id, self.child_cycle_goal_extra.id])
            + "?organization_id="
            + str(self.org.id)
        )
        response = self.client.get(url, content_type="application/json")
        summary = response.json()
        exp_summary = {
            "baseline_cycle_name": "2001 Annual",
            "baseline_total_kbtu": 200,
            "baseline_total_sqft": 20.0,
            "baseline_weighted_eui": 10,
            "current_cycle_name": "2003 Annual",
            "current_total_kbtu": 5000,
            "current_total_sqft": 150.0,
            "current_weighted_eui": 33,
            "eui_change": -230,
            "passing_committed": None,
            "passing_shared": 100,
            "shared_sqft": 150.0,
            "sqft_change": 87,
            "total_new_or_acquired": 0,
            "total_passing": 3,
            "total_properties": 2,
        }

        assert summary == exp_summary

    def test_goal_data(self):
        self.login_as_root_member()
        url = (
            reverse_lazy("api:v3:goal-cycles-data", args=[self.root_goal.id, self.root_cycle_goal.id])
            + "?organization_id="
            + str(self.org.id)
        )
        data = {
            "goal_id": self.root_goal.id,
            "page": 1,
            "per_page": 50,
            "baseline_first": True,
            "access_level_instance_id": self.org.root.id,
            "related_model_sort": False,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        data = response.json()
        assert list(data.keys()) == ["pagination", "properties", "property_lookup"]

        data = {
            "goal_id": self.root_goal.id,
            "page": 2,
            "per_page": 1,
            "baseline_first": True,
            "access_level_instance_id": self.org.root.id,
            "related_model_sort": False,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        data = response.json()
        assert len(data["properties"]) == 1
        assert data["property_lookup"] == {str(self.view31.id): self.property3.id, str(self.view33.id): self.property3.id}

    def test_related_filter(self):
        goal_note_values = {
            self.property1.id: {
                "resolution": "a",
                "question": "Is this value correct?",
                "passed_checks": True,
                "new_or_acquired": True,
            },
            # Property 2 is not in root_goal and will be ignored
            self.property2.id: {
                "resolution": "b",
                "question": "Are these values correct?",
                "passed_checks": False,
                "new_or_acquired": False,
            },
            self.property3.id: {
                "resolution": "c",
                "question": "Other or multiple flags; explain in Additional Notes field",
                "passed_checks": True,
                "new_or_acquired": True,
            },
            self.property4.id: {
                "resolution": "d",
                "question": "Is this other value correct?",
                "passed_checks": False,
                "new_or_acquired": False,
            },
        }

        for goal_note in self.root_cycle_goal.goal.goalnote_set.select_related("property"):
            for field, value in goal_note_values[goal_note.property_id].items():
                setattr(goal_note, field, value)
            goal_note.save()

        historical_note_values = {
            self.property1.id: "x",
            self.property3.id: "y",
            self.property4.id: "z",
        }
        for historical_note in HistoricalNote.objects.filter(property__in=self.root_cycle_goal.properties()):
            historical_note.text = historical_note_values.get(historical_note.property_id)
            historical_note.save()

        # sort resolution ascending
        params = f"?organization_id={self.org.id}&order_by=property__goal_note__resolution"
        path = reverse_lazy("api:v3:goal-cycles-data", args=[self.root_goal.id, self.root_cycle_goal.id])
        url = path + params
        data = {
            "goal_id": self.root_goal.id,
            "page": 1,
            "per_page": 50,
            "baseline_first": True,
            "access_level_instance_id": self.org.root.id,
            "related_model_sort": True,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        response = response.json()
        resolutions = [p["goal_note"]["resolution"] for p in response["properties"]]
        assert resolutions == ["a", "c", "d"]
        # sort resolution descending
        params = f"?organization_id={self.org.id}&order_by=-property__goal_note__resolution"
        url = path + params
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        response = response.json()
        resolutions = [p["goal_note"]["resolution"] for p in response["properties"]]
        assert resolutions == ["d", "c", "a"]

        # sort historical note text
        params = f"?organization_id={self.org.id}&order_by=-property__historical_note__text"
        url = path + params
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        response = response.json()
        historical_notes = [p["historical_note"]["text"] for p in response["properties"]]
        assert historical_notes == ["z", "y", "x"]

        # sort question
        params = f"?organization_id={self.org.id}&order_by=property__goal_note__question"
        url = path + params
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        response = response.json()
        questions = [p["goal_note"]["question"] for p in response["properties"]]
        assert questions == [
            "Is this other value correct?",
            "Is this value correct?",
            "Other or multiple flags; explain in Additional Notes field",
        ]

        # sort passed checks
        params = f"?organization_id={self.org.id}&order_by=property__goal_note__passed_checks"
        url = path + params
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        response = response.json()
        passed_checks = [p["goal_note"]["passed_checks"] for p in response["properties"]]
        assert passed_checks == [True, True, False]

        # sort new or acquired desc
        params = f"?organization_id={self.org.id}&order_by=-property__goal_note__new_or_acquired"
        url = path + params
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        response = response.json()
        passed_checks = [p["goal_note"]["passed_checks"] for p in response["properties"]]
        assert passed_checks == [False, True, True]


class TransactionGoalViewTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.root_owner_user)
        self.column_factory = FakeColumnFactory(organization=self.org)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)

        # cycles
        self.cycle1 = self.cycle_factory.get_cycle(start=datetime(2001, 1, 1), end=datetime(2002, 1, 1))
        self.cycle2 = self.cycle_factory.get_cycle(start=datetime(2002, 1, 1), end=datetime(2003, 1, 1))

        self.root_ali = self.org.root

        # columns
        transactions = Column.objects.create(
            table_name="PropertyState",
            column_name="transactions",
            organization=self.org,
            is_extra_data=True,
        )

        # properties
        # property_details_{property}{cycle}
        property_details_11 = self.property_state_factory.get_details()
        property_details_11["source_eui"] = 140
        property_details_11["gross_floor_area"] = 2
        property_details_11["extra_data"] = {"transactions": "10"}

        property_details_12 = self.property_state_factory.get_details()
        property_details_12["source_eui"] = 130
        property_details_12["gross_floor_area"] = 5
        property_details_12["extra_data"] = {"transactions": 20}

        property_details_21 = self.property_state_factory.get_details()
        property_details_21["source_eui"] = 120
        property_details_21["gross_floor_area"] = 7
        property_details_21["extra_data"] = {"transactions": "abcd"}

        property_details_22 = self.property_state_factory.get_details()
        property_details_22["source_eui"] = 100
        property_details_22["gross_floor_area"] = 10
        property_details_22["extra_data"] = {"transactions": 40}

        self.property1 = self.property_factory.get_property(access_level_instance=self.root_ali)
        self.property2 = self.property_factory.get_property(access_level_instance=self.root_ali)

        self.state_11 = self.property_state_factory.get_property_state(**property_details_11)
        self.state_12 = self.property_state_factory.get_property_state(**property_details_12)
        self.state_21 = self.property_state_factory.get_property_state(**property_details_21)
        self.state_22 = self.property_state_factory.get_property_state(**property_details_22)

        self.view11 = self.property_view_factory.get_property_view(prprty=self.property1, state=self.state_11, cycle=self.cycle1)
        self.view12 = self.property_view_factory.get_property_view(prprty=self.property1, state=self.state_12, cycle=self.cycle2)
        self.view21 = self.property_view_factory.get_property_view(prprty=self.property2, state=self.state_21, cycle=self.cycle1)
        self.view22 = self.property_view_factory.get_property_view(prprty=self.property2, state=self.state_22, cycle=self.cycle2)

        self.goal = Goal.objects.create(
            organization=self.org,
            baseline_cycle=self.cycle1,
            access_level_instance=self.root_ali,
            eui_column1=Column.objects.get(organization=self.org.id, column_name="source_eui_weather_normalized"),
            eui_column2=Column.objects.get(organization=self.org.id, column_name="source_eui"),
            eui_column3=Column.objects.get(organization=self.org.id, column_name="site_eui"),
            area_column=Column.objects.get(organization=self.org.id, column_name="gross_floor_area"),
            target_percentage=20,
            name="transaction goal",
            type="transaction",
            transactions_column=transactions,
        )
        self.cycle_goal = CycleGoal.objects.create(current_cycle=self.cycle2, goal=self.goal)

        GoalNote.objects.all().update(passed_checks=True)

    def test_portfolio_summary(self):
        url = (
            reverse_lazy("api:v3:goal-cycles-portfolio-summary", args=[self.goal.id, self.cycle_goal.id])
            + "?organization_id="
            + str(self.org.id)
        )
        response = self.client.get(url, content_type="application/json")
        summary = response.json()

        exp_summary = {
            "baseline_cycle_name": "2001 Annual",
            "baseline_total_kbtu": 1120,
            "baseline_total_sqft": 9,
            "baseline_total_transactions": 10,
            "baseline_weighted_eui": 124,
            "baseline_weighted_eui_t": 112,
            "current_cycle_name": "2002 Annual",
            "current_total_kbtu": 1650,
            "current_total_sqft": 15,
            "current_total_transactions": 60,
            "current_weighted_eui": 110,
            "current_weighted_eui_t": 28,
            "eui_change": 11,
            "eui_t_change": 75,
            "passing_committed": None,
            "passing_shared": 100,
            "shared_sqft": 15,
            "sqft_change": 40,
            "total_new_or_acquired": 0,
            "total_passing": 2,
            "total_properties": 2,
            "transactions_change": 83,
        }

        assert summary == exp_summary

    def test_goal_data(self):
        url = reverse_lazy("api:v3:goal-cycles-data", args=[self.goal.id, self.cycle_goal.id]) + "?organization_id=" + str(self.org.id)
        data = {
            "goal_id": self.goal.id,
            "page": 1,
            "per_page": 50,
            "baseline_first": True,
            "access_level_instance_id": self.org.root.id,
            "related_model_sort": False,
        }
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        data = response.json()
        assert list(data.keys()) == ["pagination", "properties", "property_lookup"]
        properties = data["properties"]

        assert properties[0]["baseline_eui_t"] == 28
        assert properties[0]["baseline_transactions"] == 10
        assert properties[0]["current_eui_t"] == 32
        assert properties[0]["current_transactions"] == 20
        assert properties[0]["eui_t_change"] == 12
        assert properties[0]["transactions_change"] == 50

        assert properties[1]["baseline_eui_t"] is None
        assert properties[1]["baseline_transactions"] is None
        assert properties[1]["current_eui_t"] == 25
        assert properties[1]["current_transactions"] == 40
        assert properties[1]["eui_t_change"] is None
        assert properties[1]["transactions_change"] is None


class IsSalesforceIdTests(SimpleTestCase):
    def test_only_salesforce_record_ids_match(self):
        for value in ("0015f000003PqRs", "0015f000003PqRsAAK"):
            assert is_salesforce_id(value), value

        arabic_indic_one = chr(0x661)  # a Unicode digit, which "\d" would match
        for value in (
            None,
            12345,
            "",
            "0015f000003PqR",
            "0015f000003PqRsA",
            "0015f000003PqRsAAKx",
            "0015f000003PqRs\n",
            "0015f000003PqR" + arabic_indic_one,
            "..%2F..%2Flimits",
            "%2e%2e%2f%2e%2e%2f%2e",
        ):
            assert not is_salesforce_id(value), value
