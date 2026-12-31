"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import ast
import copy
import json
from datetime import UTC, datetime
from urllib.parse import quote

import pytest
from django.urls import reverse
from django.utils import timezone as django_timezone
from django.utils.timezone import make_aware
from rest_framework.exceptions import NotFound

from seed.data_importer.utils import kbtu_thermal_conversion_factors, kgal_water_conversion_factors
from seed.landing.models import SEEDUser as User
from seed.models import InventoryGroup, InventoryGroupMapping, Meter, MeterReading, Property, Service, System
from seed.models.scenarios import Scenario
from seed.serializers.meter_readings import MeterReadingSerializer
from seed.test_helpers.fake import FakePropertyViewFactory
from seed.tests.util import AccessLevelBaseTestCase, AssertDictSubsetMixin, DeleteModelsTestCase
from seed.utils.organizations import create_organization


class TestMeterValidTypesUnits(DeleteModelsTestCase):
    def setUp(self):
        super().setUp()

        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**self.user_details)

    def test_view_that_returns_valid_types_and_units_for_meters(self):
        url = reverse("api:v3:properties-valid-meter-types-and-units")

        result = self.client.get(url)
        result_dict = ast.literal_eval(result.content.decode("utf-8"))

        expectation = {
            "energy": {type: list(units.keys()) for type, units in kbtu_thermal_conversion_factors("US").items()},
            "water": {type: list(units.keys()) for type, units in kgal_water_conversion_factors("US").items()},
        }
        self.assertEqual(result_dict, expectation)


class TestMeterCRUD(AssertDictSubsetMixin, DeleteModelsTestCase):
    def setUp(self):
        super().setUp()

        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **self.user_details)

        self.org, _, _ = create_organization(self.user, "meter crud test org")
        self.client.login(**self.user_details)

        # faker class for properties
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)

        self.their_user = User.objects.create_user(email="not.me@demo.com", username="not.me@demo.com", password="not.me")
        self.their_org, _, _ = create_organization(self.their_user, "not my org nor user")
        self.their_property_view_factory = FakePropertyViewFactory(organization=self.their_org)

    def test_create_meter(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric - Grid",
            "source": "GreenButton",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertDictContainsSubset(payload, response.json())

        payload = {
            "type": "Electric - Grid",
            "source": "GreenButton",
            "source_id": "/v1/User/000/UsagePoint/123fakeID/MeterReading/000",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        # verify that the source_id gets updated when GreenButton
        self.assertEqual(response.json()["source_id"], "123fakeID")
        self.assertEqual(response.json()["alias"], "Electric - Grid - GreenButton - 123fakeID")

        payload = {
            "type": "Natural Gas",
            "source": "Portfolio Manager",
            "source_id": "A Custom Source ID",
            "is_virtual": True,
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertDictContainsSubset(payload, response.json())

    def test_create_meter_with_scenario(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        # create a scenario and test again
        scenario = Scenario.objects.create(
            name="test scenario",
            property_state=property_view.state,
        )

        payload = {
            "type": "Electric - Grid",
            "source": "GreenButton",
            "source_id": "1234567890",
            "scenario_id": scenario.pk,
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["source_id"], "1234567890")
        self.assertEqual(response.json()["scenario_id"], scenario.pk)

        # check the scenario for the meter
        scenario = Scenario.objects.get(pk=scenario.pk)
        self.assertEqual(scenario.meter_set.count(), 1)
        self.assertEqual(scenario.meter_set.first().source_id, "1234567890")

    def test_create_meter_with_not_my_scenario(self):
        # verify that the scenario is not returned when not requested

        property_view_theirs = self.their_property_view_factory.get_property_view()
        their_scenario = Scenario.objects.create(
            name="test scenario",
            property_state=property_view_theirs.state,
        )

        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric - Grid",
            "source": "GreenButton",
            "source_id": "1234567890",
            "scenario_id": their_scenario.pk,
            "connection_type": "Imported",
        }
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["scenario_id"]["status"], "error")
        self.assertEqual(response.json()["scenario_id"]["message"], "Permission error assigning scenario to meter")

    def test_delete_meter(self):
        # create meter
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"
        payload = {
            "type": "Natural Gas",
            "source": "Portfolio Manager",
            "source_id": "A Custom Source ID",
            "is_virtual": True,
            "connection_type": "Imported",
        }
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertDictContainsSubset(payload, response.json())

        # verify that there is only 1 meter for property
        response = self.client.get(url, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

        meter_id = response.json()[0]["id"]
        meter_url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": property_view.id, "pk": meter_id})
            + f"?organization_id={self.org.id}"
        )
        response = self.client.delete(meter_url, content_type="application/json")
        self.assertEqual(response.status_code, 204)
        # make sure there are no meters for property
        response = self.client.get(url, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_update_meter(self):
        # create meter
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"
        payload = {
            "type": "Natural Gas",
            "source": "Portfolio Manager",
            "source_id": "A Custom Source ID",
            "is_virtual": False,
            "connection_type": "Imported",
        }
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertDictContainsSubset(payload, response.json())

        new_payload = copy.deepcopy(payload)
        new_payload["alias"] = "my name"
        meter_id = response.json()["id"]
        meter_url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": property_view.id, "pk": meter_id})
            + f"?organization_id={self.org.id}"
        )
        response = self.client.put(meter_url, data=json.dumps(new_payload), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["alias"], "my name")


class TestMetersPermissions(AccessLevelBaseTestCase, DeleteModelsTestCase):
    def setUp(self):
        super().setUp()

        self.property = self.property_factory.get_property()
        self.property_view = self.property_view_factory.get_property_view(self.property)
        self.meter = Meter.objects.create(property=self.property)
        self.meter_reading = MeterReading.objects.create(
            meter=self.meter,
            start_time=datetime(2024, 1, 1, 0, 0, tzinfo=UTC),
            end_time=datetime(2024, 1, 2, 0, 0, tzinfo=UTC),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1,
        )

    def test_get_meters_detail_permissions(self):
        meter_url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.property_view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )

        # root users can see meters in root
        self.login_as_root_member()
        response = self.client.get(meter_url)
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(meter_url)
        assert response.status_code == 404

    def test_get_meters_list_permissions(self):
        meter_url = (
            reverse("api:v3:property-meters-list", kwargs={"property_pk": self.property_view.id}) + f"?organization_id={self.org.id}"
        )

        # root users can see meters in root
        self.login_as_root_member()
        response = self.client.get(meter_url)
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(meter_url)
        assert response.status_code == 404

    def test_get_meters_delete_permissions(self):
        meter_url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.property_view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )

        # child user cannot delete meters in root
        self.login_as_child_member()
        response = self.client.delete(meter_url)
        assert response.status_code == 404

        # root users can
        self.login_as_root_member()
        response = self.client.delete(meter_url)
        assert response.status_code == 204

    def test_create_meter_permissions(self):
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": self.property_view.id}) + f"?organization_id={self.org.id}"
        payload = {"type": "Electric", "source": "Manual Entry", "source_id": "1234567890", "connection_type": "Imported"}

        # root users can create meters in root
        self.login_as_root_member()
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 201

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 404

    def test_update_meter_permissions(self):
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.property_view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )
        payload = {"type": "Electric", "source": "Manual Entry", "source_id": "boo", "connection_type": "Imported"}

        # root users can see meters in root
        self.login_as_root_member()
        response = self.client.put(url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.put(url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 404

    def test_get_meter_reading_list_permissions(self):
        meter_reading_url = (
            reverse(
                "api:v3:property-meter-readings-list",
                kwargs={
                    "property_pk": self.property_view.id,
                    "meter_pk": self.meter.id,
                },
            )
            + f"?organization_id={self.org.id}"
        )

        # root users can see meters in root
        self.login_as_root_member()
        response = self.client.get(meter_reading_url)
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(meter_reading_url)
        assert response.status_code == 404

    def test_create_meter_reading_list_permissions(self):
        meter_reading_url = (
            reverse(
                "api:v3:property-meter-readings-list",
                kwargs={
                    "property_pk": self.property_view.id,
                    "meter_pk": self.meter.id,
                },
            )
            + f"?organization_id={self.org.id}"
        )
        payload = {
            "start_time": "2024-01-01T00:00:00",
            "end_time": "2024-01-02T00:00:00",
            "reading": 12345,
            "source_unit": "kWh",
            "conversion_factor": 1,
        }

        # root users can create meter readings in root
        self.login_as_root_member()
        response = self.client.post(meter_reading_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 201

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(meter_reading_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 404

    def test_get_meter_reading_detail_permissions(self):
        meter_reading_url = (
            reverse(
                "api:v3:property-meter-readings-detail",
                kwargs={
                    "property_pk": self.property_view.id,
                    "meter_pk": self.meter.id,
                    "pk": "2024-01-01T00:00:00Z",
                },
            )
            + f"?organization_id={self.org.id}"
        )

        # root users can see meter readings in root
        self.login_as_root_member()
        response = self.client.get(meter_reading_url)
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(meter_reading_url)
        assert response.status_code == 404

    def test_update_meter_reading_detail_permissions(self):
        meter_reading_url = (
            reverse(
                "api:v3:property-meter-readings-detail",
                kwargs={
                    "property_pk": self.property_view.id,
                    "meter_pk": self.meter.id,
                    "pk": "2024-01-01T00:00:00Z",
                },
            )
            + f"?organization_id={self.org.id}"
        )
        payload = {
            "start_time": "2024-01-01T00:00:00",
            "end_time": "2024-01-02T00:00:00",
            "reading": 1337,
            "source_unit": "kWh",
            "conversion_factor": 1,
        }

        # root users can update meter readings in root
        self.login_as_root_member()
        response = self.client.put(meter_reading_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.put(meter_reading_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 404

    def test_delete_meter_reading_detail_permissions(self):
        meter_reading_url = (
            reverse(
                "api:v3:property-meter-readings-detail",
                kwargs={
                    "property_pk": self.property_view.id,
                    "meter_pk": self.meter.id,
                    "pk": "2024-01-01T00:00:00Z",
                },
            )
            + f"?organization_id={self.org.id}"
        )

        # child user cannot delete meter readings in root
        self.login_as_child_member()
        response = self.client.delete(meter_reading_url)
        assert response.status_code == 404

        # root users can
        self.login_as_root_member()
        response = self.client.delete(meter_reading_url)
        assert response.status_code == 204

    def test_create_meter_reading_for_meter_of_another_property(self):
        child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        child_property_view = self.property_view_factory.get_property_view(child_property)
        child_meter = Meter.objects.create(property=child_property)
        payload = {
            "start_time": "2024-02-01T00:00:00",
            "end_time": "2024-02-02T00:00:00",
            "reading": 42,
            "source_unit": "kWh",
            "conversion_factor": 1,
        }

        def readings_url(meter):
            return (
                reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": child_property_view.id, "meter_pk": meter.id})
                + f"?organization_id={self.org.id}"
            )

        # child users can add readings to the meters of their properties
        self.login_as_child_member()
        response = self.client.post(readings_url(child_meter), data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 201

        # but not to the meter of a root property, through the view of their own property
        response = self.client.post(readings_url(self.meter), data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 404
        assert not MeterReading.objects.filter(meter=self.meter, reading=42).exists()

    def test_meters_of_missing_property_view(self):
        property_view = self.property_view_factory.get_property_view(self.property)
        property_view_id = property_view.id
        property_view.delete()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view_id}) + f"?organization_id={self.org.id}"

        self.login_as_root_member()
        response = self.client.get(url)
        assert response.status_code == 404

    def test_update_meter_of_another_property(self):
        other_property_view = self.property_view_factory.get_property_view()
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": other_property_view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )

        self.login_as_root_member()
        response = self.client.put(url, data=json.dumps({"alias": "not my meter"}), content_type="application/json")
        assert response.status_code == 404
        self.meter.refresh_from_db()
        assert self.meter.alias != "not my meter"

    def test_update_meter_connection_is_scoped_to_organization(self):
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.property_view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_group = InventoryGroup.objects.create(name="other group", organization=other_org, access_level_instance=other_org.root)
        other_service = Service.objects.create(name="other service", system=System.objects.create(name="other system", group=other_group))
        self.login_as_root_member()

        # another organization's service can't be connected
        data = {"connection_config": {"service_id": other_service.id, "direction": "imported", "use": "using"}}
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 400
        self.meter.refresh_from_db()
        assert self.meter.service is None

        # the organization's services can
        group = InventoryGroup.objects.create(name="group", organization=self.org, access_level_instance=self.org.root)
        InventoryGroupMapping.objects.create(property=self.property, group=group)
        service = Service.objects.create(name="service", system=System.objects.create(name="system", group=group))
        data["connection_config"]["service_id"] = service.id
        response = self.client.put(url, data=json.dumps(data), content_type="application/json")
        assert response.status_code == 200
        self.meter.refresh_from_db()
        assert self.meter.service == service
        assert self.meter.connection_type == Meter.RECEIVING_SERVICE

    def test_create_meter_with_scenario_outside_access_level(self):
        child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        child_property_view = self.property_view_factory.get_property_view(child_property)
        child_scenario = Scenario.objects.create(name="child scenario", property_state=child_property_view.state)
        root_scenario = Scenario.objects.create(name="root scenario", property_state=self.property_view.state)
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": child_property_view.id}) + f"?organization_id={self.org.id}"
        payload = {"type": "Electric", "source": "Manual Entry", "source_id": "1234567890", "connection_type": "Imported"}
        self.login_as_child_member()

        # child users can't assign the scenario of a property outside their access level
        response = self.client.post(url, data=json.dumps({**payload, "scenario_id": root_scenario.id}), content_type="application/json")
        assert response.status_code == 400
        assert response.json()["scenario_id"]["message"] == "Permission error assigning scenario to meter"
        assert not root_scenario.meter_set.exists()

        # but can assign the scenarios of their own properties
        response = self.client.post(url, data=json.dumps({**payload, "scenario_id": child_scenario.id}), content_type="application/json")
        assert response.status_code == 201
        assert response.json()["scenario_id"] == child_scenario.id
        assert response.json()["scenario_name"] == "child scenario"


class TestMeterReadingCRUD(DeleteModelsTestCase):
    def setUp(self):
        super().setUp()

        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user, "meter crud test org")
        self.client.login(**self.user_details)

        # faker class for properties
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)

    def test_monthly_usage_of_a_property_without_meters_is_empty(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:properties-meter-usage", kwargs={"pk": property_view.id}) + f"?organization_id={self.org.id}"

        response = self.client.post(url, json.dumps({"interval": "Month", "excluded_meter_ids": []}), content_type="application/json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["readings"], [])

    def test_create_meter_readings(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        # create meter readings
        url = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
            + f"?organization_id={self.org.id}"
        )

        # write a few values to the database
        for values in [
            ("2022-01-05 05:00:00", "2022-01-05 06:00:00", 6.0),
            ("2022-01-05 06:00:00", "2022-01-05 07:00:00", 12.0),
            ("2022-01-05 07:00:00", "2022-01-05 08:00:00", 18.0),
        ]:
            payload = {
                "start_time": values[0],
                "end_time": values[1],
                "reading": values[2],
                "source_unit": "Wh (Watt-hours)",
                # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
                "conversion_factor": 0.00341,
            }

            response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["reading"], values[2])

        # read all the values from the meter and check the results
        response = self.client.get(url, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 3)

    def test_create_two_meters_readings(self):
        """Test edge case to make sure that data for two different meters don't overwrite each other"""
        property_view = self.property_view_factory.get_property_view()
        url_meters = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id})
        url_meters += f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }
        response = self.client.post(url_meters, data=json.dumps(payload), content_type="application/json")
        meter_pk_1 = response.json()["id"]

        payload = {
            "type": "Natural Gas",
            "source": "Manual Entry",
            "source_id": "9876543210",
            "connection_type": "Imported",
        }
        response = self.client.post(url_meters, data=json.dumps(payload), content_type="application/json")
        meter_pk_2 = response.json()["id"]

        # create meter readings
        url_1 = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk_1})
            + f"?organization_id={self.org.id}"
        )
        url_2 = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk_2})
            + f"?organization_id={self.org.id}"
        )

        readings_1 = {
            "start_time": "2022-01-05 05:00:00",
            "end_time": "2022-01-05 06:00:00",
            "reading": 6.0,
            "source_unit": "Wh (Watt-hours)",
            "conversion_factor": 0.00341,
        }
        readings_2 = readings_1.copy()
        readings_2["reading"] = -6.0

        response_1 = self.client.post(url_1, data=json.dumps(readings_1), content_type="application/json")
        response_2 = self.client.post(url_2, data=json.dumps(readings_2), content_type="application/json")
        self.assertEqual(response_1.status_code, 201)
        self.assertEqual(response_2.status_code, 201)

        # check that there are two meters
        url_meters = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id})
        response_meters = self.client.get(url_meters, content_type="application/json")
        self.assertEqual(len(response_meters.json()), 2)

        # read all the values from the meter and check the results
        response_1 = self.client.get(url_1, content_type="application/json")
        response_2 = self.client.get(url_2, content_type="application/json")
        self.assertEqual(response_1.status_code, 200)
        self.assertEqual(response_2.status_code, 200)
        # check that the results are different between the two meters
        self.assertEqual(len(response_1.json()), 1)
        self.assertEqual(len(response_2.json()), 1)
        self.assertEqual(response_1.json()[0]["reading"], 6.0)
        self.assertEqual(response_2.json()[0]["reading"], -6.0)

    def test_create_two_meters_bulk_readings(self):
        """Test edge case to make sure that data for two different meters don't overwrite each other"""
        property_view = self.property_view_factory.get_property_view()
        url_meters = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id})
        url_meters += f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }
        response = self.client.post(url_meters, data=json.dumps(payload), content_type="application/json")
        meter_pk_1 = response.json()["id"]

        payload = {
            "type": "Natural Gas",
            "source": "Manual Entry",
            "source_id": "9876543210",
            "connection_type": "Imported",
        }
        response = self.client.post(url_meters, data=json.dumps(payload), content_type="application/json")
        meter_pk_2 = response.json()["id"]

        # create meter readings
        url_1 = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk_1})
            + f"?organization_id={self.org.id}"
        )
        url_2 = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk_2})
            + f"?organization_id={self.org.id}"
        )

        # write a few values to the database
        for values in [
            ("2022-01-05 05:00:00", "2022-01-05 06:00:00", 6.0),
            ("2022-01-05 06:00:00", "2022-01-05 07:00:00", 12.0),
            ("2022-01-05 07:00:00", "2022-01-05 08:00:00", 18.0),
        ]:
            payload = {
                "start_time": values[0],
                "end_time": values[1],
                "reading": values[2],
                "source_unit": "Wh (Watt-hours)",
                # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
                "conversion_factor": 0.00341,
            }

            response = self.client.post(url_1, data=json.dumps(payload), content_type="application/json")
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["reading"], values[2])
            # for the second readings just negate the reading value
            payload["reading"] = -values[2]
            response = self.client.post(url_2, data=json.dumps(payload), content_type="application/json")
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["reading"], -values[2])

        # check that there are two meters
        url_meters = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id})
        response_meters = self.client.get(url_meters, content_type="application/json")
        self.assertEqual(len(response_meters.json()), 2)

        # read all the values from the meter and check the results
        response_1 = self.client.get(url_1, content_type="application/json")
        response_2 = self.client.get(url_2, content_type="application/json")
        self.assertEqual(response_1.status_code, 200)
        self.assertEqual(response_2.status_code, 200)
        # check that the results are different between the two meters
        self.assertEqual(len(response_1.json()), 3)
        self.assertEqual(len(response_2.json()), 3)
        self.assertEqual(response_1.json()[0]["reading"], 6.0)
        self.assertEqual(response_2.json()[0]["reading"], -6.0)

    def test_error_with_time_aware(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        # create meter readings
        url = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
            + f"?organization_id={self.org.id}"
        )

        # write a few values to the database
        payload = {
            "start_time": "2023-02-14T22:27:30Z",
            "end_time": "2023-02-14T22:28:30Z",
            "reading": 1000000,
            "source_unit": "Wh (Watt-hours)",
            # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
            "conversion_factor": 0.00341,
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["message"], "start_time must be non-time zone aware")

        # verify that the end_time also errors
        payload = {
            "start_time": "2023-02-14T22:27:30",
            "end_time": "2023-02-14T22:28:30Z",
            "reading": 1000000,
            "source_unit": "Wh (Watt-hours)",
            # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
            "conversion_factor": 0.00341,
        }
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["message"], "end_time must be non-time zone aware")

    def test_bulk_import(self):
        # create property
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        url = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
            + f"?organization_id={self.org.id}"
        )

        # prepare the data in bulk format
        payload = []
        for values in [
            ("2022-01-05 05:00:00", "2022-01-05 06:00:00", 22.2),
            ("2022-01-05 06:00:00", "2022-01-05 07:00:00", 44.4),
            ("2022-01-05 07:00:00", "2022-01-05 08:00:00", 88.8),
        ]:
            payload.append(
                {
                    "start_time": values[0],
                    "end_time": values[1],
                    "reading": values[2],
                    "source_unit": "Wh (Watt-hours)",
                    # conversion_factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
                    "conversion_factor": 0.00341,
                }
            )

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()[0]["reading"], 22.2)
        self.assertEqual(response.json()[1]["reading"], 44.4)

        # read all the values from the meter and check the results
        response = self.client.get(url, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 3)

    def test_bulk_import_duplicate_dates(self):
        """Bulk Meter Readings with duplicate start_time and end_time pairs will be rejected to avoid sql errors"""

        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id})
        url += f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        url = reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
        url += f"?organization_id={self.org.id}"

        # prepare the data in bulk format
        reading1 = {
            "start_time": "2022-01-05 05:00:00",
            "end_time": "2022-01-05 06:00:00",
            "reading": 10,
            "source_unit": "Wh (Watt-hours)",
            # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
            "conversion_factor": 0.00341,
        }
        reading2 = dict(reading1)
        reading2["end_time"] = "2022-01-05 07:00:00"
        payload = [reading1, reading2]

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()[0]["reading"], 10)
        self.assertEqual(response.json()[1]["reading"], 10)

        # Duplicate start and end times will be rejected
        payload = [reading1, reading1]
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["non_field_errors"], ["Error: Each reading must have a unique combination of start_time end end_time."]
        )

    def test_bulk_import_rejects_time_aware_values(self):
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Electric",
            "source": "Manual Entry",
            "source_id": "1234567890",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        url = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
            + f"?organization_id={self.org.id}"
        )

        payload = [
            {
                "start_time": "2023-02-14T22:27:30Z",
                "end_time": "2023-02-14T22:28:30",
                "reading": 1000000,
                "source_unit": "Wh (Watt-hours)",
                "conversion_factor": 0.00341,
            }
        ]

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "error")
        self.assertEqual(response.json()["message"], "start_time must be non-time zone aware")

    def test_delete_meter_readings(self):
        # would be nice to make a factory out of the meter / meter reading requests
        property_view = self.property_view_factory.get_property_view()
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": property_view.id}) + f"?organization_id={self.org.id}"

        payload = {
            "type": "Natural Gas",
            "source": "Manual Entry",
            "source_id": "9876543210",
            "connection_type": "Imported",
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        meter_pk = response.json()["id"]

        # create meter reading  property-meter-readings-list
        url = (
            reverse("api:v3:property-meter-readings-list", kwargs={"property_pk": property_view.id, "meter_pk": meter_pk})
            + f"?organization_id={self.org.id}"
        )

        payload = {
            "start_time": "2022-01-05 05:00:00",
            "end_time": "2022-01-05 06:00:00",
            "reading": 10,
            "source_unit": "kBtu (Thousand BTU)",
            # conversion factor is required and is the conversion from the source unit to kBTU (1 Wh = 0.00341 kBtu)
            "conversion_factor": 1,
        }

        response = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["reading"], 10)
        reading_id = response.json()["id"]

        # now delete the item and verify that there are no more readings in the database
        detail_url = (
            reverse(
                "api:v3:property-meter-readings-detail",
                kwargs={"property_pk": property_view.id, "meter_pk": meter_pk, "pk": reading_id},
            )
            + f"?organization_id={self.org.id}"
        )
        response = self.client.get(detail_url, content_type="application/json")
        self.assertEqual(response.status_code, 200)

        response = self.client.delete(detail_url, content_type="application/json")
        self.assertEqual(response.status_code, 204)

        # read all the values from the meter and check the results
        response = self.client.get(url, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)


class TestMeterReadingPrimaryKey(DeleteModelsTestCase):
    """Readings of different meters can share a start_time, so operations on one reading mustn't touch the others"""

    def setUp(self):
        super().setUp()

        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user, "meter reading pk test org")
        self.client.login(**self.user_details)

        self.property_view = FakePropertyViewFactory(organization=self.org).get_property_view()
        self.meter_1 = Meter.objects.create(property=self.property_view.property)
        self.meter_2 = Meter.objects.create(property=self.property_view.property)

        self.tz = django_timezone.get_default_timezone()
        self.start_time = make_aware(datetime(2024, 1, 1), timezone=self.tz)
        self.end_time = make_aware(datetime(2024, 2, 1), timezone=self.tz)
        self.reading_1 = self._create_reading(self.meter_1, self.start_time, self.end_time, 1)
        self.reading_2 = self._create_reading(self.meter_2, self.start_time, self.end_time, 2)

    def _create_reading(self, meter, start_time, end_time, reading):
        return MeterReading.objects.create(
            meter=meter, start_time=start_time, end_time=end_time, reading=reading, source_unit="kBtu (thousand Btu)", conversion_factor=1
        )

    def _detail_url(self, meter, start_time, end_time=None):
        url = reverse(
            "api:v3:property-meter-readings-detail",
            kwargs={"property_pk": self.property_view.id, "meter_pk": meter.id, "pk": start_time.isoformat()},
        )
        url += f"?organization_id={self.org.id}"
        if end_time is not None:
            url += f"&end_time={quote(end_time.isoformat())}"
        return url

    def _payload(self, start_time, end_time, reading):
        # The API takes naive datetimes in the server's time zone
        return json.dumps(
            {
                "start_time": start_time.astimezone(self.tz).replace(tzinfo=None).isoformat(),
                "end_time": end_time.astimezone(self.tz).replace(tzinfo=None).isoformat(),
                "reading": reading,
                "source_unit": "kBtu (thousand Btu)",
                "conversion_factor": 1,
            }
        )

    def test_pk_is_meter_start_time_and_end_time(self):
        self.assertEqual(self.reading_1.pk, (self.meter_1.id, self.start_time, self.end_time))

    def test_saving_a_new_reading_does_not_overwrite_another_meters_reading(self):
        later_end_time = make_aware(datetime(2024, 3, 1), timezone=self.tz)
        MeterReading(
            meter=self.meter_2, start_time=self.start_time, end_time=later_end_time, reading=3, source_unit="kBtu", conversion_factor=1
        ).save()

        self.assertEqual(MeterReading.objects.count(), 3)
        self.reading_1.refresh_from_db()
        self.assertEqual(self.reading_1.reading, 1)
        self.assertEqual(self.reading_1.meter_id, self.meter_1.id)

    def test_deleting_a_reading_instance_only_deletes_that_reading(self):
        self.reading_2.delete()

        self.assertEqual(list(MeterReading.objects.values_list("meter_id", flat=True)), [self.meter_1.id])

    def test_retrieve_reading(self):
        response = self.client.get(self._detail_url(self.meter_2, self.start_time))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reading"], 2)

        # Clients use the returned id as the detail URL's pk
        url = reverse(
            "api:v3:property-meter-readings-detail",
            kwargs={"property_pk": self.property_view.id, "meter_pk": self.meter_2.id, "pk": response.json()["id"]},
        )
        response = self.client.get(url + f"?organization_id={self.org.id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reading"], 2)

    def test_retrieve_reading_with_invalid_start_time(self):
        url = reverse(
            "api:v3:property-meter-readings-detail",
            kwargs={"property_pk": self.property_view.id, "meter_pk": self.meter_1.id, "pk": "not-a-date"},
        )
        response = self.client.get(url + f"?organization_id={self.org.id}")

        self.assertEqual(response.status_code, 404)

    def test_delete_reading_only_deletes_that_meters_reading(self):
        response = self.client.delete(self._detail_url(self.meter_1, self.start_time))

        self.assertEqual(response.status_code, 204)
        self.assertEqual(list(MeterReading.objects.values_list("meter_id", flat=True)), [self.meter_2.id])

    def test_update_reading_only_updates_that_meters_reading(self):
        response = self.client.put(
            self._detail_url(self.meter_1, self.start_time),
            self._payload(self.start_time, self.end_time, 100),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reading"], 100)
        self.assertEqual(
            sorted(MeterReading.objects.values_list("meter_id", "reading")),
            [(self.meter_1.id, 100), (self.meter_2.id, 2)],
        )

    def test_update_reading_end_time_updates_it_in_place(self):
        new_end_time = make_aware(datetime(2024, 1, 15), timezone=self.tz)
        response = self.client.put(
            self._detail_url(self.meter_1, self.start_time),
            self._payload(self.start_time, new_end_time, 1),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.meter_1.meter_readings.values_list("end_time", flat=True)), [new_end_time])
        self.reading_2.refresh_from_db()
        self.assertEqual(self.reading_2.end_time, self.end_time)

    def test_update_reading_start_time_moves_it_to_another_chunk(self):
        # seed_meterreading is a hypertable with 7 day chunks, so this start_time is in a different chunk
        new_start_time = make_aware(datetime(2024, 3, 1), timezone=self.tz)
        new_end_time = make_aware(datetime(2024, 4, 1), timezone=self.tz)
        response = self.client.put(
            self._detail_url(self.meter_1, self.start_time),
            self._payload(new_start_time, new_end_time, 1),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.meter_1.meter_readings.values_list("start_time", "end_time")), [(new_start_time, new_end_time)])
        self.assertEqual(list(self.meter_2.meter_readings.values_list("start_time", flat=True)), [self.start_time])

    def test_update_reading_with_invalid_data_is_rejected(self):
        payload = json.loads(self._payload(self.start_time, self.end_time, 1))
        payload["conversion_factor"] = None
        response = self.client.put(self._detail_url(self.meter_1, self.start_time), json.dumps(payload), content_type="application/json")

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("already exists", response.json()["message"])
        self.reading_1.refresh_from_db()
        self.assertEqual(self.reading_1.conversion_factor, 1)

    def _update_stale_reading(self, stale_reading, start_time, end_time, reading):
        # Mimics a PUT whose get_object() loaded the reading before a concurrent request changed it
        validated_data = {"start_time": start_time, "end_time": end_time, "reading": reading, "source_unit": "kBtu", "conversion_factor": 1}
        MeterReadingSerializer().update(stale_reading, validated_data)

    def test_moving_a_reading_that_was_concurrently_moved_is_rejected(self):
        stale_reading = MeterReading.objects.get(pk=self.reading_1.pk)
        moved_start_time = make_aware(datetime(2024, 3, 1), timezone=self.tz)
        moved_end_time = make_aware(datetime(2024, 4, 1), timezone=self.tz)
        self._update_stale_reading(MeterReading.objects.get(pk=self.reading_1.pk), moved_start_time, moved_end_time, 1)

        with pytest.raises(NotFound):
            self._update_stale_reading(
                stale_reading, make_aware(datetime(2024, 5, 1), timezone=self.tz), make_aware(datetime(2024, 6, 1), timezone=self.tz), 1
            )

        self.assertEqual(list(self.meter_1.meter_readings.values_list("start_time", flat=True)), [moved_start_time])

    def test_updating_a_reading_that_was_concurrently_deleted_is_rejected(self):
        stale_reading = MeterReading.objects.get(pk=self.reading_1.pk)
        self.reading_1.delete()

        with pytest.raises(NotFound):
            self._update_stale_reading(stale_reading, self.start_time, self.end_time, 100)

        self.assertFalse(self.meter_1.meter_readings.exists())

    def test_update_reading_to_an_existing_readings_times_is_rejected(self):
        other_end_time = make_aware(datetime(2024, 1, 15), timezone=self.tz)
        self._create_reading(self.meter_1, self.start_time, other_end_time, 3)

        response = self.client.put(
            self._detail_url(self.meter_1, self.start_time, end_time=other_end_time),
            self._payload(self.start_time, self.end_time, 3),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(sorted(self.meter_1.meter_readings.values_list("end_time", "reading")), [(other_end_time, 3), (self.end_time, 1)])

    def test_readings_sharing_a_start_time_require_end_time(self):
        other_end_time = make_aware(datetime(2024, 1, 15), timezone=self.tz)
        self._create_reading(self.meter_1, self.start_time, other_end_time, 3)

        response = self.client.get(self._detail_url(self.meter_1, self.start_time))
        self.assertEqual(response.status_code, 400)

        response = self.client.get(self._detail_url(self.meter_1, self.start_time, end_time=other_end_time))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reading"], 3)

        response = self.client.delete(self._detail_url(self.meter_1, self.start_time, end_time=other_end_time))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(sorted(MeterReading.objects.values_list("meter_id", "reading")), [(self.meter_1.id, 1), (self.meter_2.id, 2)])


class TestMeterReadingPermission(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()

        self.property = Property.objects.create(organization=self.org, access_level_instance=self.org.root)
        self.view = self.property_view_factory.get_property_view(prprty=self.property)
        self.meter = Meter.objects.create(property=self.property)

    def test_meter_readings_list(self):
        url = reverse("api:v3:property-meters-list", args=[self.view.id]) + f"?organization_id={self.org.pk}"

        # root member can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 200

        # child member cannot
        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 404

    def test_meter_readings_get(self):
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )

        # root member can
        self.login_as_root_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 200

        # child member cannot
        self.login_as_child_member()
        resp = self.client.get(url, content_type="application/json")
        assert resp.status_code == 404

    def test_meter_readings_update(self):
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )
        param = json.dumps({"type": "Electric", "source": "Manual Entry", "source_id": "boo", "connection_type": "Imported"})

        # root member can
        self.login_as_root_member()
        resp = self.client.put(url, param, content_type="application/json")
        assert resp.status_code == 200

        # child member cannot
        self.login_as_child_member()
        resp = self.client.put(url, param, content_type="application/json")
        assert resp.status_code == 404

    def test_meter_readings_create(self):
        url = reverse("api:v3:property-meters-list", kwargs={"property_pk": self.view.id}) + f"?organization_id={self.org.id}"
        param = json.dumps({"type": "Electric", "source": "Manual Entry", "source_id": "boo", "connection_type": "Imported"})

        # root member can
        self.login_as_root_member()
        resp = self.client.post(url, param, content_type="application/json")
        assert resp.status_code == 201

        # child member cannot
        self.login_as_child_member()
        resp = self.client.post(url, param, content_type="application/json")
        assert resp.status_code == 404

    def test_meter_readings_delete(self):
        url = (
            reverse("api:v3:property-meters-detail", kwargs={"property_pk": self.view.id, "pk": self.meter.id})
            + f"?organization_id={self.org.id}"
        )

        # child member cannot
        self.login_as_child_member()
        resp = self.client.delete(url, content_type="application/json")
        assert resp.status_code == 404

        # root member can
        self.login_as_root_member()
        resp = self.client.delete(url, content_type="application/json")
        assert resp.status_code == 204
