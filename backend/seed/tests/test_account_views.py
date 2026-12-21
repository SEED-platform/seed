"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import base64
import contextlib
import json
from datetime import date
from importlib import import_module
from unittest import mock

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse_lazy
from rest_framework_simplejwt.tokens import AccessToken

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.exceptions import InsufficientPermissionError
from seed.lib.superperms.orgs.models import ROLE_MEMBER, ROLE_OWNER, ROLE_VIEWER, Organization, OrganizationUser
from seed.models.columns import Column
from seed.models.cycles import Cycle
from seed.models.properties import PropertyState
from seed.models.tax_lots import TaxLotState
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyViewFactory, FakeTaxLotFactory, FakeTaxLotViewFactory
from seed.tests.util import AccessLevelBaseTestCase, FakeRequest
from seed.utils.encrypt import _warn_once, decrypt_secret, encrypt_secret, is_encrypted
from seed.utils.organizations import create_organization
from seed.utils.users import get_js_role, get_role_from_js
from seed.views.main import _get_default_org
from seed.views.main import _get_default_org as get_default_org_for_user
from seed.views.v3.organizations import _dict_org

# Organization credentials, which only superusers and users of the organization's root access level instance can change
ORGANIZATION_CREDENTIALS = {
    "mapquest_api_key": "mapquest-key",
    "better_analysis_api_key": "better-key",
    "at_organization_token": "at-token",
    "audit_template_user": "at-user@demo.com",
    "audit_template_password": "at-password",
}
# The credentials that others receive: the secrets are blank, but the Audit Template user tells clients that Audit Template
# is set up (e.g., to enable exporting the properties of the user's access level instance to it)
BLANK_ORGANIZATION_CREDENTIALS = {**dict.fromkeys(ORGANIZATION_CREDENTIALS, ""), "audit_template_user": "at-user@demo.com"}


class AccountsViewTests(TestCase):
    """
    Tests of the SEED accounts
    """

    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user, "my org")
        self.cycle = Cycle.objects.filter(organization=self.org).first()
        self.client.login(**user_details)
        self.fake_request = FakeRequest(user=self.user)
        self.maxDiff = None

        year = date.today().year - 1
        self.cal_year_name = f"{year} Calendar Year"

    def test_dict_org(self):
        """_dict_org turns our org structure into a json payload."""

        expected_single_org_payload = {
            "name": "my org",
            "org_id": self.org.pk,
            "id": self.org.pk,
            "number_of_users": 1,
            "user_is_owner": True,
            "user_role": "owner",
            "owners": [{"first_name": "Johnny", "last_name": "Energy", "email": "test_user@demo.com", "id": self.user.pk}],
            "sub_orgs": [],
            "is_parent": True,
            "parent_id": self.org.pk,
            "display_units_eui": "kBtu/ft**2/year",
            "display_units_area": "ft**2",
            "display_units_ghg": "MtCO2e/year",
            "display_units_ghg_intensity": "kgCO2e/ft**2/year",
            "display_units_water_use": "kgal/year",
            "display_units_wui": "gal/ft**2/year",
            "display_decimal_places": 2,
            "cycles": [{"name": self.cal_year_name, "cycle_id": self.cycle.pk, "num_properties": 0, "num_taxlots": 0}],
            "created": self.org.created.strftime("%Y-%m-%d"),
            "mapquest_api_key": "",
            "max_data_charted": 3000,
            "geocoding_enabled": True,
            "better_analysis_api_key": "",
            "property_display_field": "address_line_1",
            "taxlot_display_field": "address_line_1",
            "display_meter_units": Organization._default_display_meter_units,
            "display_meter_water_units": Organization._default_display_meter_water_units,
            "thermal_conversion_assumption": Organization.US,
            "comstock_enabled": False,
            "new_user_email_from": "info@seed-platform.org",
            "new_user_email_subject": "New SEED account",
            "new_user_email_content": "Hello {{first_name}},\nYou are receiving this e-mail because you have been registered for a SEED account.\nSEED is easy, flexible, and cost effective software designed to help organizations clean, manage and share information about large portfolios of buildings. SEED is a free, open source web application that you can use privately.  While SEED was originally designed to help cities and States implement benchmarking programs for public or private buildings, it has the potential to be useful for many other activities by public entities, efficiency programs and private companies.\nPlease go to the following page and setup your account:\n{{sign_up_link}}",
            "new_user_email_signature": "The SEED Team",
            "at_organization_token": "",
            "audit_template_user": "",
            "audit_template_password": "",
            "audit_template_report_type": "Demo City Report",
            "audit_template_city_id": None,
            "audit_template_conditional_import": True,
            "audit_template_export_federal": False,
            "audit_template_export_measures": False,
            "audit_template_export_meters": False,
            "audit_template_federal_agency": None,
            "audit_template_status_types": "Complies",
            "audit_template_sync_enabled": False,
            "audit_template_tracking_id_field": "custom_id_1",
            "audit_template_tracking_id_name": "City Custom Building ID",
            "salesforce_enabled": False,
            "bb_salesforce_enabled": False,
            "ubid_threshold": 1.0,
            "inventory_count": 0,
            "access_level_names": [self.org.name],
            "public_feed_enabled": False,
            "public_feed_labels": False,
            "public_geojson_enabled": False,
            "default_reports_x_axis_options": [],
            "default_reports_y_axis_options": [],
            "require_2fa": False,
        }

        org_payload = _dict_org(self.fake_request, [self.org])

        self.assertEqual(len(org_payload), 1)
        # pull out and test the URLs that can be configured differently based on the test environment.
        better_url = org_payload[0].pop("better_host_url")
        self.assertRegex(better_url, r"^https://.*better.*$")
        at_url = org_payload[0].pop("at_host_url")
        self.assertRegex(at_url, r"^https://.*labworks.*$|https://buildingenergyscore.energy.gov$")
        self.assertDictEqual(org_payload[0], expected_single_org_payload)

        # Now let's make sure that we pick up related buildings correctly.
        for _x in range(10):
            ps = PropertyState.objects.create(organization=self.org, raw_access_level_instance=self.org.root)
            ps.promote(self.cycle)
            ps.save()

        for _x in range(5):
            ts = TaxLotState.objects.create(organization=self.org, raw_access_level_instance=self.org.root)
            ts.promote(self.cycle)
            ts.save()

        expected_single_org_payload.update(
            {
                "cycles": [{"num_taxlots": 5, "num_properties": 10, "name": self.cal_year_name, "cycle_id": self.cycle.pk}],
                "inventory_count": 15,
            }
        )

        org_payload_2 = _dict_org(self.fake_request, [self.org])[0]
        # pop the urls again
        org_payload_2.pop("better_host_url")
        org_payload_2.pop("at_host_url")
        self.assertDictEqual(org_payload_2, expected_single_org_payload)

    def test_dict_org_w_member_in_parent_and_child(self):
        """What happens when a user has a role in parent and child."""

        new_org, _, _ = create_organization(self.user, "sub")
        new_org.parent_org = self.org
        new_org.save()
        new_cycle = Cycle.objects.filter(organization=new_org).first()

        expected_multiple_org_payload = {
            "name": "my org",
            "org_id": self.org.pk,
            "id": self.org.pk,
            "number_of_users": 1,
            "user_is_owner": True,
            "user_role": "owner",
            "owners": [{"first_name": "Johnny", "last_name": "Energy", "email": "test_user@demo.com", "id": self.user.pk}],
            "sub_orgs": [
                {
                    "name": "sub",
                    "access_level_names": ["sub"],
                    "org_id": new_org.pk,
                    "id": new_org.pk,
                    "number_of_users": 1,
                    "user_is_owner": True,
                    "user_role": "owner",
                    "owners": [{"first_name": "Johnny", "last_name": "Energy", "email": "test_user@demo.com", "id": self.user.pk}],
                    "sub_orgs": [],
                    "is_parent": False,
                    "parent_id": self.org.pk,
                    "display_units_eui": "kBtu/ft**2/year",
                    "display_units_area": "ft**2",
                    "display_units_ghg": "MtCO2e/year",
                    "display_units_ghg_intensity": "kgCO2e/ft**2/year",
                    "display_units_water_use": "kgal/year",
                    "display_units_wui": "gal/ft**2/year",
                    "display_decimal_places": 2,
                    "cycles": [{"name": self.cal_year_name, "cycle_id": new_cycle.pk, "num_properties": 0, "num_taxlots": 0}],
                    "created": new_org.created.strftime("%Y-%m-%d"),
                    "mapquest_api_key": "",
                    "max_data_charted": 3000,
                    "geocoding_enabled": True,
                    "better_analysis_api_key": "",
                    "property_display_field": "address_line_1",
                    "taxlot_display_field": "address_line_1",
                    "display_meter_units": Organization._default_display_meter_units,
                    "display_meter_water_units": Organization._default_display_meter_water_units,
                    "thermal_conversion_assumption": Organization.US,
                    "comstock_enabled": False,
                    "new_user_email_from": "info@seed-platform.org",
                    "new_user_email_subject": "New SEED account",
                    "new_user_email_content": "Hello {{first_name}},\nYou are receiving this e-mail because you have been registered for a SEED account.\nSEED is easy, flexible, and cost effective software designed to help organizations clean, manage and share information about large portfolios of buildings. SEED is a free, open source web application that you can use privately.  While SEED was originally designed to help cities and States implement benchmarking programs for public or private buildings, it has the potential to be useful for many other activities by public entities, efficiency programs and private companies.\nPlease go to the following page and setup your account:\n{{sign_up_link}}",
                    "new_user_email_signature": "The SEED Team",
                    "at_organization_token": "",
                    "audit_template_user": "",
                    "audit_template_password": "",
                    "audit_template_report_type": "Demo City Report",
                    "audit_template_city_id": None,
                    "audit_template_conditional_import": True,
                    "audit_template_export_federal": False,
                    "audit_template_export_measures": False,
                    "audit_template_export_meters": False,
                    "audit_template_federal_agency": None,
                    "audit_template_status_types": "Complies",
                    "audit_template_sync_enabled": False,
                    "audit_template_tracking_id_field": "custom_id_1",
                    "audit_template_tracking_id_name": "City Custom Building ID",
                    "salesforce_enabled": False,
                    "bb_salesforce_enabled": False,
                    "ubid_threshold": 1.0,
                    "inventory_count": 0,
                    "public_feed_enabled": False,
                    "public_feed_labels": False,
                    "public_geojson_enabled": False,
                    "default_reports_x_axis_options": [],
                    "default_reports_y_axis_options": [],
                    "require_2fa": False,
                }
            ],
            "is_parent": True,
            "parent_id": self.org.pk,
            "display_units_eui": "kBtu/ft**2/year",
            "display_units_area": "ft**2",
            "display_units_ghg": "MtCO2e/year",
            "display_units_ghg_intensity": "kgCO2e/ft**2/year",
            "display_units_water_use": "kgal/year",
            "display_units_wui": "gal/ft**2/year",
            "display_decimal_places": 2,
            "cycles": [{"name": self.cal_year_name, "cycle_id": self.cycle.pk, "num_properties": 0, "num_taxlots": 0}],
            "created": self.org.created.strftime("%Y-%m-%d"),
            "mapquest_api_key": "",
            "max_data_charted": 3000,
            "geocoding_enabled": True,
            "better_analysis_api_key": "",
            "property_display_field": "address_line_1",
            "taxlot_display_field": "address_line_1",
            "display_meter_units": Organization._default_display_meter_units,
            "display_meter_water_units": Organization._default_display_meter_water_units,
            "thermal_conversion_assumption": Organization.US,
            "comstock_enabled": False,
            "new_user_email_from": "info@seed-platform.org",
            "new_user_email_subject": "New SEED account",
            "new_user_email_content": "Hello {{first_name}},\nYou are receiving this e-mail because you have been registered for a SEED account.\nSEED is easy, flexible, and cost effective software designed to help organizations clean, manage and share information about large portfolios of buildings. SEED is a free, open source web application that you can use privately.  While SEED was originally designed to help cities and States implement benchmarking programs for public or private buildings, it has the potential to be useful for many other activities by public entities, efficiency programs and private companies.\nPlease go to the following page and setup your account:\n{{sign_up_link}}",
            "new_user_email_signature": "The SEED Team",
            "at_organization_token": "",
            "audit_template_user": "",
            "audit_template_password": "",
            "audit_template_report_type": "Demo City Report",
            "audit_template_city_id": None,
            "audit_template_conditional_import": True,
            "audit_template_export_federal": False,
            "audit_template_export_measures": False,
            "audit_template_export_meters": False,
            "audit_template_federal_agency": None,
            "audit_template_status_types": "Complies",
            "audit_template_sync_enabled": False,
            "audit_template_tracking_id_field": "custom_id_1",
            "audit_template_tracking_id_name": "City Custom Building ID",
            "salesforce_enabled": False,
            "bb_salesforce_enabled": False,
            "ubid_threshold": 1.0,
            "inventory_count": 0,
            "access_level_names": ["my org"],
            "public_feed_enabled": False,
            "public_feed_labels": False,
            "public_geojson_enabled": False,
            "default_reports_x_axis_options": [],
            "default_reports_y_axis_options": [],
            "require_2fa": False,
        }

        org_payload = _dict_org(self.fake_request, Organization.objects.all())

        # pop the better and at urls
        org_payload[0].pop("better_host_url")
        org_payload[0].pop("at_host_url")
        org_payload[0]["sub_orgs"][0].pop("better_host_url")
        org_payload[0]["sub_orgs"][0].pop("at_host_url")

        self.assertEqual(len(org_payload), 2)
        self.assertDictEqual(org_payload[0], expected_multiple_org_payload)

    def test_get_organizations(self):
        """tests accounts.get_organizations"""
        resp = self.client.get(
            reverse_lazy("api:v3:organizations-list"),
            content_type="application/json",
        )
        orgs = json.loads(resp.content)["organizations"]
        org = orgs[0]
        self.assertEqual(org["name"], "my org")
        self.assertEqual(org["number_of_users"], 1)
        self.assertDictEqual(
            org["owners"][0],
            {
                "email": "test_user@demo.com",
                "first_name": "Johnny",
                "last_name": "Energy",
                "id": self.user.pk,  # since this could change
            },
        )
        self.assertTrue(org["user_is_owner"])

    def test_get_organization_no_org(self):
        """test for error when no organization_id sent"""
        with pytest.raises(NoReverseMatch):
            self.client.get(
                reverse_lazy("api:v3:organizations-detail"),
                content_type="application/json",
            )

    def test_get_organization_std_case(self):
        """test normal case"""
        resp = self.client.get(
            reverse_lazy("api:v3:organizations-detail", args=[self.org.id]),
            content_type="application/json",
        )

        org = json.loads(resp.content)["organization"]
        self.assertEqual(org["name"], "my org")
        self.assertEqual(org["number_of_users"], 1)
        self.assertDictEqual(
            org["owners"][0],
            {
                "email": "test_user@demo.com",
                "first_name": "Johnny",
                "last_name": "Energy",
                "id": self.user.pk,  # since this could change
            },
        )
        self.assertTrue(org["user_is_owner"])

    def test_get_organization_user_not_owner(self):
        """test for the case where a user does not have access"""
        other_user = User.objects.create(
            username="tester@be.com",
            email="tester@be.com",
        )
        other_org, _, _ = create_organization(other_user, "not my org")

        resp = self.client.get(
            reverse_lazy("api:v3:organizations-detail", args=[other_org.id]),
            content_type="application/json",
        )
        self.assertEqual(json.loads(resp.content), {"status": "error", "message": "No relationship to organization"})

    def test_get_organization_org_doesnt_exist(self):
        """test for the case where a user does not have access"""
        resp = self.client.get(
            reverse_lazy("api:v3:organizations-detail", args=[self.org.id + 100]),
            content_type="application/json",
        )
        self.assertEqual(json.loads(resp.content), {"status": "error", "message": "Organization does not exist"})

    def test_remove_user_from_org_std(self):
        """test removing a user"""
        # normal case
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, access_level_instance_id=self.org.root.id)

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[self.org.id, u.id]),
        )
        self.assertDictEqual(
            json.loads(resp.content),
            {
                "status": "success",
            },
        )

    def test_cannot_leave_org_empty(self):
        """test removing a user"""
        self.assertEqual(self.org.users.count(), 1)

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[self.org.id, self.user.id]),
        )
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "an organization must have at least one member"})

    def test_cannot_leave_org_with_no_owner(self):
        """test removing a user"""
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, role=ROLE_MEMBER, access_level_instance_id=self.org.root.id)
        self.assertEqual(self.org.users.count(), 2)

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[self.org.id, self.user.id]),
        )
        self.assertDictEqual(
            json.loads(resp.content), {"status": "error", "message": "an organization must have at least one owner level member"}
        )

    def test_remove_user_from_org_user_dne(self):
        """DNE = does not exist"""
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, access_level_instance_id=self.org.root.id)

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[self.org.id, 9999]),
        )
        # The same response as for an existing user who isn't a member, so that it doesn't reveal which IDs exist
        self.assertEqual(resp.status_code, 404)
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "user is not a member of the organization"})

    def test_remove_user_from_org_org_dne(self):
        """DNE = does not exist"""
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, access_level_instance_id=self.org.root.id)

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[9999, u.id]),
        )
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "Organization does not exist"})

    def test_remove_user_from_org_not_member(self):
        u = User.objects.create(username="b@b.com", email="b@be.com")

        resp = self.client.delete(
            reverse_lazy("api:v3:organization-users-remove", args=[self.org.id, u.id]),
        )
        self.assertEqual(resp.status_code, 404)
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "user is not a member of the organization"})
        self.assertTrue(OrganizationUser.objects.filter(organization=self.org, user=self.user).exists())

    def test_dict_org_hides_credentials_of_sub_orgs_user_does_not_belong_to(self):
        sub_org_owner = User.objects.create(username="sub@be.com", email="sub@be.com")
        sub_org, _, _ = create_organization(sub_org_owner, "sub")
        sub_org.parent_org = self.org
        sub_org.mapquest_api_key = encrypt_secret("mapquest-key")
        sub_org.better_analysis_api_key = encrypt_secret("better-key")
        sub_org.at_organization_token = encrypt_secret("at-token")
        sub_org.audit_template_user = "at-user"
        sub_org.audit_template_password = encrypt_secret("at-password")
        sub_org.save()
        credentials = [
            "mapquest_api_key",
            "better_analysis_api_key",
            "at_organization_token",
            "audit_template_user",
            "audit_template_password",
        ]

        # members of the parent organization who do not belong to the sub-organization do not receive its credentials
        sub_org_payload = _dict_org(self.fake_request, [self.org])[0]["sub_orgs"][0]
        self.assertEqual(sub_org_payload["name"], "sub")
        self.assertEqual({key: sub_org_payload[key] for key in credentials}, dict.fromkeys(credentials, ""))

        # sub-organization members do
        sub_org.add_member(self.user, sub_org.root.id, ROLE_VIEWER)
        sub_org_payload = _dict_org(self.fake_request, [self.org])[0]["sub_orgs"][0]
        self.assertEqual(
            {key: sub_org_payload[key] for key in credentials},
            {
                "mapquest_api_key": "mapquest-key",
                "better_analysis_api_key": "better-key",
                "at_organization_token": "at-token",
                "audit_template_user": "at-user",
                "audit_template_password": "at-password",
            },
        )

    def test_get_js_role(self):
        self.assertEqual(get_js_role(ROLE_OWNER), "owner")
        self.assertEqual(get_js_role(ROLE_MEMBER), "member")
        self.assertEqual(get_js_role(ROLE_VIEWER), "viewer")

    def test_get_role_from_js(self):
        self.assertEqual(get_role_from_js("owner"), ROLE_OWNER)
        self.assertEqual(get_role_from_js("member"), ROLE_MEMBER)
        self.assertEqual(get_role_from_js("viewer"), ROLE_VIEWER)

    def test_update_role(self):
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, role=ROLE_VIEWER, access_level_instance_id=self.org.root.id)

        ou = OrganizationUser.objects.get(user_id=u.id, organization_id=self.org.id)
        self.assertEqual(ou.role_level, ROLE_VIEWER)

        resp = self.client.put(
            reverse_lazy("api:v3:user-role", args=[u.id]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"organization_id": self.org.id, "role": "member"}),
            content_type="application/json",
        )
        ou = OrganizationUser.objects.get(user_id=u.id, organization_id=self.org.id)
        self.assertDictEqual(json.loads(resp.content), {"status": "success"})
        self.assertEqual(ou.role_level, ROLE_MEMBER)

    def test_update_access_level_instance(self):
        # Setup
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, role=ROLE_VIEWER, access_level_instance_id=self.org.root.id)
        org_user = OrganizationUser.objects.get(user=u)

        self.org.access_level_names = ["root", "child"]
        self.org.save()
        child_ali = self.org.add_new_access_level_instance(self.org.root.id, "child")

        # Action
        resp = self.client.put(
            reverse_lazy("api:v3:user-access-level-instance", args=[u.id]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"access_level_instance_id": child_ali.id}),
            content_type="application/json",
        )

        # Assertion
        assert resp.status_code == 200
        assert OrganizationUser.objects.get(pk=org_user.pk).access_level_instance_id == child_ali.id

    def test_cannot_update_owner_access_level_instance_to_non_root(self):
        self.org.access_level_names = ["root", "child"]
        self.org.save()
        child_ali = self.org.add_new_access_level_instance(self.org.root.id, "child")

        resp = self.client.put(
            reverse_lazy("api:v3:user-access-level-instance", args=[self.user.id]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"access_level_instance_id": child_ali.id}),
            content_type="application/json",
        )

        assert resp.status_code == 400
        assert resp.json() == {"status": "error", "message": "Owners must belong to the root ali."}
        assert OrganizationUser.objects.get(user=self.user, organization=self.org).access_level_instance_id == self.org.root.id

    def test_allowed_to_update_role_if_not_last_owner(self):
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, role=ROLE_OWNER, access_level_instance_id=self.org.root.id)

        ou = OrganizationUser.objects.get(user_id=self.user.id, organization_id=self.org.id)
        self.assertEqual(ou.role_level, ROLE_OWNER)

        resp = self.client.put(
            reverse_lazy("api:v3:user-role", args=[self.user.id]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"role": "member", "organization_id": str(self.org.id)}),
            content_type="application/json",
        )
        ou = OrganizationUser.objects.get(user_id=self.user.id, organization_id=self.org.id)
        self.assertDictEqual(json.loads(resp.content), {"status": "success"})
        self.assertEqual(ou.role_level, ROLE_MEMBER)

    def test_cannot_update_role_if_last_owner(self):
        u = User.objects.create(username="b@b.com", email="b@be.com")
        self.org.add_member(u, role=ROLE_MEMBER, access_level_instance_id=self.org.root.id)

        ou = OrganizationUser.objects.get(user_id=self.user.id, organization_id=self.org.id)
        self.assertEqual(ou.role_level, ROLE_OWNER)

        resp = self.client.put(
            reverse_lazy("api:v3:user-role", args=[self.user.id]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"organization_id": self.org.id, "role": "owner"}),
            content_type="application/json",
        )
        ou = OrganizationUser.objects.get(user_id=self.user.id, organization_id=self.org.id)
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "an organization must have at least one owner"})
        self.assertEqual(ou.role_level, ROLE_OWNER)

    def test_update_role_no_perms(self):
        """Test trying to change your own role when you are not an owner."""
        ou = OrganizationUser.objects.get(user=self.user, organization=self.org)
        ou.role_level = ROLE_MEMBER
        ou.save()

        url = reverse_lazy("api:v3:user-role", args=[self.user.id])
        post_data = {"organization_id": self.org.id, "role": "owner"}

        # TODO: currently superperms just raises an exception, rather
        #  than returning an HttpResponse. Update this when that changes.
        with contextlib.suppress(InsufficientPermissionError):
            self.client.put(url, data=json.dumps(post_data), content_type="application/json")

        # ensure we did not just become owner
        self.assertFalse(self.org.is_owner(self.user))

    def test_bad_save_request(self):
        """A malformed request should return error-containing json."""
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.id])

        res = self.client.put(url, data={}, content_type="application/json")
        response = json.loads(res.content)
        # don't really care what the message is
        self.assertEqual(response["status"], "error")

    def test_query_threshold(self):
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.id])
        post_data = {"organization": {"query_threshold": 27, "name": self.org.name}}

        self.client.put(url, data=json.dumps(post_data), content_type="application/json")
        # reload org
        org = Organization.objects.get(pk=self.org.pk)
        self.assertEqual(org.query_threshold, 27)

    def test_save_settings_encrypts_audit_template_password(self):
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.id])

        def save(status_code=200, **posted_org):
            res = self.client.put(url, data=json.dumps({"organization": posted_org}), content_type="application/json")
            self.assertEqual(res.status_code, status_code, res.content)
            return res

        def stored():
            return Organization.objects.get(pk=self.org.pk).audit_template_password

        save(audit_template_password="  at:password$ ")
        token = stored()
        self.assertTrue(is_encrypted(token))
        self.assertNotIn("at:password", token)
        self.assertEqual(
            _dict_org(self.fake_request, [Organization.objects.get(pk=self.org.pk)])[0]["audit_template_password"], "  at:password$ "
        )

        # omitting the password, or submitting the same one, keeps the stored value
        save(query_threshold=5)
        self.assertEqual(stored(), token)
        save(audit_template_password="  at:password$ ")
        self.assertEqual(stored(), token)

        # invalid passwords are rejected before anything is saved
        for invalid in ["x" * 129, True, {"a": 1}, "\ud800"]:
            with self.subTest(invalid=invalid):
                res = save(400, audit_template_password=invalid, query_threshold=6)
                self.assertIn("audit_template_password", res.json()["message"])
                self.assertEqual(stored(), token)
                self.assertNotEqual(Organization.objects.get(pk=self.org.pk).query_threshold, 6)

        # "" and null clear the password
        save(audit_template_password="")
        self.assertEqual(stored(), "")
        save(audit_template_password="at-password")
        save(audit_template_password=None)
        self.assertEqual(stored(), "")

    def test_save_settings_keeps_undecryptable_audit_template_password(self):
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.id])
        with override_settings(SECRET_KEY="another-secret-key"):
            token = encrypt_secret("at-password")
        Organization.objects.filter(pk=self.org.pk).update(audit_template_password=token)

        _warn_once.cache_clear()
        with self.assertLogs("seed.utils.encrypt", "WARNING"):
            payload = _dict_org(self.fake_request, [Organization.objects.get(pk=self.org.pk)])[0]
        self.assertEqual(payload["audit_template_password"], "")

        # re-saving the settings that were returned keeps the value (in case its key is restored)
        post_data = {"organization": {"audit_template_password": payload["audit_template_password"], "query_threshold": 5}}
        res = self.client.put(url, data=json.dumps(post_data), content_type="application/json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Organization.objects.get(pk=self.org.pk).audit_template_password, token)

        # null clears it
        post_data = {"organization": {"audit_template_password": None}}
        res = self.client.put(url, data=json.dumps(post_data), content_type="application/json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Organization.objects.get(pk=self.org.pk).audit_template_password, "")

    def test_save_settings_encrypts_api_keys_and_tokens(self):
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.id])
        fields = ["mapquest_api_key", "better_analysis_api_key", "at_organization_token"]

        def save(status_code=200, **posted_org):
            res = self.client.put(url, data=json.dumps({"organization": posted_org}), content_type="application/json")
            self.assertEqual(res.status_code, status_code, res.content)
            return res

        def stored():
            org = Organization.objects.get(pk=self.org.pk)
            return {field: getattr(org, field) for field in fields}

        # keys and tokens are trimmed, encrypted, and returned in plaintext
        save(**{field: f" {field}-value " for field in fields})
        tokens = stored()
        for field in fields:
            self.assertTrue(is_encrypted(tokens[field]), field)
            self.assertNotIn(f"{field}-value", tokens[field])
        payload = _dict_org(self.fake_request, [Organization.objects.get(pk=self.org.pk)])[0]
        self.assertEqual({field: payload[field] for field in fields}, {field: f"{field}-value" for field in fields})

        # omitting them (which previously cleared the keys and stored the token as "False"), or submitting the same
        # values, keeps the stored values
        save(query_threshold=5)
        self.assertEqual(stored(), tokens)
        save(**{field: f"{field}-value" for field in fields})
        self.assertEqual(stored(), tokens)

        # invalid values are rejected before anything is saved
        for field in fields:
            with self.subTest(field=field):
                res = save(400, **{field: "x" * 129, "query_threshold": 6})
                self.assertIn(field, res.json()["message"])
                self.assertEqual(stored(), tokens)
                self.assertNotEqual(Organization.objects.get(pk=self.org.pk).query_threshold, 6)

        # "" and null clear them
        save(mapquest_api_key="", better_analysis_api_key=None, at_organization_token="  ")
        self.assertEqual(stored(), dict.fromkeys(fields, ""))

    def test_get_shared_fields_none(self):
        url = reverse_lazy("api:v3:organizations-shared-fields", args=[self.org.pk])
        res = self.client.get(url)
        response = json.loads(res.content)
        self.assertEqual(response, {"status": "success", "public_fields": []})

    def test_add_shared_fields(self):
        url = reverse_lazy("api:v3:organizations-save-settings", args=[self.org.pk])

        columns = list(Column.objects.filter(organization=self.org).values("id", "table_name", "column_name"))
        ubid_id = next(c for c in columns if c["table_name"] == "PropertyState" and c["column_name"] == "ubid")["id"]
        address_line_1_id = next(c for c in columns if c["table_name"] == "PropertyState" and c["column_name"] == "address_line_1")["id"]

        # There are already several columns in the database due to the create_organization method
        payload = {
            "organization_id": self.org.pk,
            "organization": {
                "owners": self.user.pk,
                "query_threshold": 2,
                "name": self.org.name,
                "public_fields": [
                    {
                        "id": ubid_id,
                        "displayName": "UBID",
                        "name": "ubid",
                        "dataType": "string",
                        "related": False,
                        "sharedFieldType": "Public",
                        "table_name": "PropertyState",
                        "column_name": "ubid",
                        "public_checked": True,
                    },
                    {
                        "id": address_line_1_id,
                        "displayName": "Address Line 1 (Property)",
                        "name": "address_line_1",
                        "dataType": "string",
                        "related": False,
                        "column_name": "address_line_1",
                        "sharedFieldType": "None",
                        "table_name": "PropertyState",
                        "public_checked": True,
                    },
                ],
                "default_reports_x_axis_options": [],
                "default_reports_y_axis_options": [],
            },
        }

        self.client.put(url, json.dumps(payload), content_type="application/json")

        fields = Column.objects.filter(organization=self.org, shared_field_type=Column.SHARED_PUBLIC).values_list(
            "table_name", "column_name"
        )

        # fields = self.org.exportable_fields.values_list('name', flat=True)
        self.assertTrue(("PropertyState", "ubid") in fields)
        self.assertTrue(("PropertyState", "address_line_1") in fields)
        self.assertEqual(len(fields), 2)

    def test_update_user(self):
        """test for update_user"""
        user_data = {"first_name": "bob", "last_name": "d", "email": "some@hgg.com"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-detail", args=[self.user.pk]),
            json.dumps(user_data),
            content_type="application/json",
        )
        (
            initial_org_id,
            initial_org_name,
            initial_org_user_role,
            access_level_instance_name,
            access_level_instance_id,
            is_ali_root,
            is_ali_leaf,
            org_user_id,
            settings,
        ) = get_default_org_for_user(self.user)
        profile = {
            "username": "some@hgg.com",
            "email": "some@hgg.com",
            "first_name": "bob",
            "last_name": "d",
            "ali_id": access_level_instance_id,
            "ali_name": access_level_instance_name,
            "api_key": "",
            "is_ali_root": is_ali_root,
            "is_ali_leaf": is_ali_leaf,
            "org_id": initial_org_id,
            "org_name": initial_org_name,
            "org_role": initial_org_user_role,
            "pk": self.user.pk,
            "id": self.user.pk,
            "color_scheme": "auto",
            "two_factor_method": "disabled",
            "is_superuser": self.user.is_superuser,
            "org_user_id": org_user_id,
            "settings": settings,
        }
        self.assertEqual(json.loads(resp.content), profile)

    def test_update_user_invalid(self):
        User.objects.create_user(username="other@demo.com", email="other@demo.com", password="test_pass")
        url = reverse_lazy("api:v3:user-detail", args=[self.user.pk])

        # the email (which is also the username) is required, must be valid, and must not belong to another user
        for user_data in (
            {"first_name": "bob", "last_name": "d"},
            {"first_name": "bob", "last_name": "d", "email": ""},
            {"first_name": "bob", "last_name": "d", "email": "not-an-email"},
            {"first_name": "bob", "last_name": "d", "email": "Other@demo.com"},
            {"first_name": "bob", "last_name": "d" * 31, "email": "test_user@demo.com"},
        ):
            resp = self.client.put(url, json.dumps(user_data), content_type="application/json")
            self.assertEqual(resp.status_code, 400)

        user = User.objects.get(pk=self.user.pk)
        self.assertEqual((user.username, user.email, user.first_name), ("test_user@demo.com", "test_user@demo.com", "Johnny"))

        # changing only the case of your own email is allowed
        resp = self.client.put(
            url, json.dumps({"first_name": "bob", "last_name": "d", "email": "Test_User@demo.com"}), content_type="application/json"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(User.objects.get(pk=self.user.pk).username, "test_user@demo.com")

    def test_get_user_profile(self):
        """test for get_user_profile"""
        resp = self.client.get(
            reverse_lazy("api:v3:user-detail", args=[self.user.pk]),
            content_type="application/json",
        )
        (
            initial_org_id,
            initial_org_name,
            initial_org_user_role,
            access_level_instance_name,
            access_level_instance_id,
            is_ali_root,
            is_ali_leaf,
            org_user_id,
            settings,
        ) = get_default_org_for_user(self.user)
        profile = {
            "username": "test_user@demo.com",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
            "ali_id": access_level_instance_id,
            "ali_name": access_level_instance_name,
            "api_key": "",
            "is_ali_root": is_ali_root,
            "is_ali_leaf": is_ali_leaf,
            "org_id": initial_org_id,
            "org_name": initial_org_name,
            "org_role": initial_org_user_role,
            "pk": self.user.pk,
            "id": self.user.pk,
            "color_scheme": "auto",
            "two_factor_method": "disabled",
            "is_superuser": self.user.is_superuser,
            "org_user_id": org_user_id,
            "settings": settings,
        }

        self.assertEqual(json.loads(resp.content), profile)
        resp = self.client.post(
            reverse_lazy("api:v3:user-generate-api-key", args=[self.user.pk]),
            content_type="application/json",
        )
        resp = self.client.get(
            reverse_lazy("api:v3:user-detail", args=[self.user.pk]),
            content_type="application/json",
        )
        profile["api_key"] = User.objects.get(pk=self.user.pk).api_key
        self.assertEqual(json.loads(resp.content), profile)

    def test_color_scheme_applies_to_all_of_a_users_organizations(self):
        other_org, _, _ = create_organization(self.user, "other org")
        other_user = User.objects.create_user(username="other@demo.com", email="other@demo.com", password="test_pass")
        org_users = OrganizationUser.objects.filter(user=self.user).order_by("pk")
        settings = list(org_users.values_list("settings", flat=True))
        current_url = reverse_lazy("api:v3:user-current")
        self.assertEqual(self.client.get(current_url).json()["color_scheme"], "auto")

        resp = self.client.put(
            reverse_lazy("api:v4:users-color-scheme"), json.dumps({"color_scheme": "dark"}), content_type="application/json"
        )
        self.assertEqual((resp.status_code, resp.json()), (200, {"color_scheme": "dark"}))

        for org in (self.org, other_org):
            User.objects.filter(pk=self.user.pk).update(default_organization=org)
            current_user = self.client.get(current_url).json()
            self.assertEqual((current_user["org_id"], current_user["color_scheme"]), (org.pk, "dark"))

        # it isn't saved with any organization, and nobody else's changes
        self.assertEqual(list(org_users.values_list("settings", flat=True)), settings)
        other_user.refresh_from_db()
        self.assertEqual(other_user.color_scheme, "auto")

    def test_color_scheme_and_default_organization_changes_do_not_undo_each_other(self):
        other_org, _, _ = create_organization(self.user, "other org")
        color_scheme_url = reverse_lazy("api:v4:users-color-scheme")
        organization_url = f"{reverse_lazy('api:v3:user-default-organization', args=[self.user.pk])}?organization_id={other_org.pk}"
        save = User.save

        # the other change is made after the request loads the user, but before it saves them
        for url, data, simultaneous_change in (
            (color_scheme_url, {"color_scheme": "dark"}, {"default_organization": other_org}),
            (organization_url, {}, {"color_scheme": "dark"}),
        ):
            with self.subTest(simultaneous_change=simultaneous_change):
                User.objects.filter(pk=self.user.pk).update(color_scheme="auto", default_organization=self.org)

                def save_after_change(user, *args, change=simultaneous_change, **kwargs):
                    User.objects.filter(pk=user.pk).update(**change)
                    save(user, *args, **kwargs)

                with mock.patch.object(User, "save", autospec=True, side_effect=save_after_change) as mock_save:
                    resp = self.client.put(url, json.dumps(data), content_type="application/json")

                self.assertEqual(resp.status_code, 200)
                mock_save.assert_called_once()
                self.user.refresh_from_db()
                self.assertEqual((self.user.color_scheme, self.user.default_organization), ("dark", other_org))

    def test_set_color_scheme_validation(self):
        url = reverse_lazy("api:v4:users-color-scheme")
        for data in (
            {"color_scheme": "sepia"},
            {"color_scheme": ""},
            {"color_scheme": None},
            {"color_scheme": ["dark"]},
            {"colorScheme": "dark"},
            {},
        ):
            with self.subTest(data=data):
                resp = self.client.put(url, json.dumps(data), content_type="application/json")
                self.assertEqual(resp.status_code, 400)
                self.assertEqual(list(resp.json()["message"]), ["color_scheme"])

        # nothing else about the user can be changed
        resp = self.client.put(
            url, json.dumps({"color_scheme": "light", "is_superuser": True, "username": "new@demo.com"}), content_type="application/json"
        )
        self.assertEqual((resp.status_code, resp.json()), (200, {"color_scheme": "light"}))
        user = User.objects.get(pk=self.user.pk)
        self.assertEqual((user.color_scheme, user.is_superuser, user.username), ("light", False, "test_user@demo.com"))

        self.client.logout()
        resp = self.client.put(url, json.dumps({"color_scheme": "dark"}), content_type="application/json")
        self.assertEqual(resp.status_code, 403)
        user.refresh_from_db()
        self.assertEqual(user.color_scheme, "light")

    def test_migration_removes_color_schemes_from_organization_settings(self):
        org_user = OrganizationUser.objects.get(user=self.user, organization=self.org)
        migration = import_module("seed.lib.superperms.orgs.migrations.0049_remove_color_scheme_settings")

        for before, after in (
            (
                {"colorScheme": "dark", "cycleId": 1, "insights": {"colorScheme": "kept"}},
                {"cycleId": 1, "insights": {"colorScheme": "kept"}},
            ),
            ({"colorScheme": None}, {}),
            ({"cycleId": 1}, {"cycleId": 1}),
            ({}, {}),
            (None, None),
            (["colorScheme"], ["colorScheme"]),
            ("colorScheme", "colorScheme"),
        ):
            with self.subTest(before=before):
                OrganizationUser.objects.filter(pk=org_user.pk).update(settings=before)
                migration.remove_color_scheme_settings(apps, None)
                org_user.refresh_from_db()
                self.assertEqual(org_user.settings, after)

    def test_other_user_ids_get_the_same_response_whether_or_not_they_exist(self):
        other = User.objects.create_user(username="other@demo.com", email="other@demo.com", password="other_pass")
        missing_id = User.objects.order_by("-pk").first().pk + 1000

        for method, url_name in (
            ("get", "api:v3:user-detail"),
            ("put", "api:v3:user-detail"),
            ("post", "api:v3:user-generate-api-key"),
            ("put", "api:v3:user-set-password"),
        ):
            with self.subTest(method=method, url_name=url_name):
                responses = [
                    self.client.generic(method.upper(), reverse_lazy(url_name, args=[pk]), "{}", content_type="application/json")
                    for pk in (other.pk, missing_id, "abc")
                ]
                self.assertEqual([r.status_code for r in responses], [404] * 3)
                self.assertEqual([r.json() for r in responses], [{"status": "error", "message": "No such resource."}] * 3)

        other.refresh_from_db()
        self.assertEqual(other.api_key, "")
        self.assertTrue(other.check_password("other_pass"))

    def test_generate_api_key(self):
        """test for generate_api_key
        will pick up user.api_key when it's ready
        """
        resp = self.client.post(
            reverse_lazy("api:v3:user-generate-api-key", args=[self.user.pk]),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        api_key = user.api_key

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "success",
                "api_key": api_key,
            },
        )

    def test_set_password(self):
        """test for set_password"""
        password_payload = {"current_password": "test_pass", "password_1": "new passwordD3", "password_2": "new passwordD3"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertTrue(user.check_password("new passwordD3"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "success",
            },
        )

    def test_set_password_keeps_session(self):
        """changing the password does not log the user out of their current session"""
        password_payload = {"current_password": "test_pass", "password_1": "new passwordD3", "password_2": "new passwordD3"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)

        resp = self.client.get(reverse_lazy("api:v3:user-current"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["id"], self.user.pk)

    def test_set_password_without_a_matching_session_leaves_sessions_alone(self):
        """JWT and API key callers have no session to update, and must not update another user's session"""
        other_user_details = {"username": "other_user@demo.com", "password": "test_pass", "email": "other_user@demo.com"}
        other_user = User.objects.create_user(**other_user_details)
        self.user.generate_key()
        api_key = base64.urlsafe_b64encode(f"{self.user.username}:{self.user.api_key}".encode()).decode()
        cases = (
            ("API key, no session", {"Authorization": f"Basic {api_key}"}, False),
            ("Bearer token, no session", {"Authorization": f"Bearer {AccessToken.for_user(self.user)}"}, False),
            ("Bearer token, another user's session", {"Authorization": f"Bearer {AccessToken.for_user(self.user)}"}, True),
        )
        url = reverse_lazy("api:v3:user-set-password", args=[self.user.pk])
        current_password = "test_pass"
        for i, (description, headers, other_session) in enumerate(cases):
            with self.subTest(description):
                self.client.logout()
                if other_session:
                    self.client.login(**other_user_details)
                new_password = f"new passwordD3{i}"
                payload = {"current_password": current_password, "password_1": new_password, "password_2": new_password}
                with mock.patch("seed.views.v3.users.update_session_auth_hash", wraps=update_session_auth_hash) as update_hash:
                    resp = self.client.put(url, json.dumps(payload), content_type="application/json", headers=headers)
                self.assertEqual(resp.status_code, 200, resp.content)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password(new_password))
                current_password = new_password

                update_hash.assert_not_called()
                self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
                if other_session:
                    # the other user's session is still valid
                    resp = self.client.get(reverse_lazy("api:v3:user-current"))
                    self.assertEqual(resp.status_code, 200)
                    self.assertEqual(resp.json()["id"], other_user.pk)

    def test_set_password_only_put(self):
        """test for set_password only allowing put"""
        password_payload = {"current_password": "test_pass", "password_1": "new password", "password_2": "new password"}
        resp = self.client.post(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(resp.status_code, 405)
        self.assertEqual(
            json.loads(resp.content),
            {
                "detail": 'Method "POST" not allowed.',
            },
        )

        resp = self.client.get(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            password_payload,
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(resp.status_code, 405)
        self.assertEqual(json.loads(resp.content), {"detail": 'Method "GET" not allowed.'})

    def test_set_password_error_messages(self):
        """test for set_password produces proper messages"""
        # check current password is invalid
        password_payload = {"current_password": "test_pass INVALID", "password_1": "new password", "password_2": "new password"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": "current password is not valid",
            },
        )
        # check passwords don't match
        password_payload = {"current_password": "test_pass", "password_1": "new password", "password_2": "non matching password"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": "entered password do not match",
            },
        )

    def test_set_password_meets_password_reqs(self):
        """test for set_password meets password reqs"""
        # check new password is less than 8 chars
        password_payload = {"current_password": "test_pass", "password_1": "new1234", "password_2": "new1234"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": "This password is too short. It must contain at least 8 characters.",
            },
        )
        # check new password is has uppercase letters
        password_payload = {"current_password": "test_pass", "password_1": "newnewnew", "password_2": "newnewnew"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": ("This password must contain at least 1 uppercase characters."),
            },
        )
        # check new password is has lowercase letters
        password_payload = {"current_password": "test_pass", "password_1": "NEWNEWNEW", "password_2": "NEWNEWNEW"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": ("This password must contain at least 1 lowercase characters."),
            },
        )
        # check new password is has alphanumeric letters
        password_payload = {"current_password": "test_pass", "password_1": "nNEWNEWNEW", "password_2": "nNEWNEWNEW"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": ("This password must contain at least 1 numeric characters."),
            },
        )
        password_payload = {"current_password": "test_pass", "password_1": "12345678", "password_2": "12345678"}
        resp = self.client.put(
            reverse_lazy("api:v3:user-set-password", args=[self.user.pk]),
            json.dumps(password_payload),
            content_type="application/json",
        )
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(user.check_password("new password"))

        self.assertEqual(
            json.loads(resp.content),
            {
                "status": "error",
                "message": "This password is too common.",
            },
        )

    def test_create_sub_org(self):
        payload = {"sub_org_name": "test", "sub_org_owner_email": self.user.email}
        resp = self.client.post(
            reverse_lazy("api:v3:organizations-sub-org", args=[self.org.pk]),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual("success", json.loads(resp.content)["status"])
        self.assertTrue(Organization.objects.filter(name="test").exists())

    def test_sub_org_owner_must_be_a_member(self):
        outsider = User.objects.create_user(username="outsider@demo.com", email="outsider@demo.com", password="outsider_pass")

        for email in (outsider.email, "nobody@demo.com"):
            payload = {"sub_org_name": f"Sub {email}", "sub_org_owner_email": email}
            resp = self.client.post(
                reverse_lazy("api:v3:organizations-sub-org", args=[self.org.pk]), data=json.dumps(payload), content_type="application/json"
            )
            # The same response whether or not an account has the email
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(resp.json()["message"], f"No member of this organization has the email address ({email})")

        self.assertFalse(Organization.objects.filter(name__startswith="Sub ").exists())
        self.assertFalse(OrganizationUser.objects.filter(user=outsider).exists())


class AccountsViewAHTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.taxlot_factory = FakeTaxLotFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)
        self.taxlot_view_factory = FakeTaxLotViewFactory(organization=self.org)

        self.child_viewer_user_details = {"username": "child_viewer@demo.com", "password": "test_pass"}
        self.child_viewer_user = User.objects.create_user(**self.child_viewer_user_details)
        self.org.add_member(self.child_viewer_user, self.child_level_instance.pk, ROLE_VIEWER)
        self.org.save()

        self.cycle = self.org.cycles.first()
        # create 5 properties and 3 taxlots for both users
        for i in range(5):
            self.property_view_factory.get_property_view(organization=self.org, cycle=self.cycle, user=self.root_owner_user)
            if i < 3:
                self.taxlot_view_factory.get_taxlot_view(organization=self.org, cycle=self.cycle, user=self.root_owner_user)

        for i in range(5):
            prprty = self.property_factory.get_property(organization=self.org, access_level_instance=self.child_level_instance)
            taxlot = self.taxlot_factory.get_taxlot(organization=self.org, access_level_instance=self.child_level_instance)
            self.property_view_factory.get_property_view(organization=self.org, cycle=self.cycle, prprty=prprty)
            if i < 3:
                self.taxlot_view_factory.get_taxlot_view(organization=self.org, cycle=self.cycle, taxlot=taxlot)

    def test_org_data_permissions(self):
        """
        Org data for non owners:
        - does not include organization owners list
        - number of properties/taxlots include only those the user has ALI access to
        """
        self.login_as_root_owner()
        response = self.client.get(reverse_lazy("api:v3:organizations-list"))
        data = response.json()["organizations"][0]

        self.assertEqual(len(data["owners"]), 2)
        cycle_data = data["cycles"][0]
        self.assertEqual(cycle_data["num_properties"], 10)
        self.assertEqual(cycle_data["num_taxlots"], 6)

        # member can see owners, child sees limited properties/taxlots
        self.login_as_child_member()
        response = self.client.get(reverse_lazy("api:v3:organizations-list"))

        data = response.json()["organizations"][0]
        self.assertEqual(len(data["owners"]), 2)
        cycle_data = data["cycles"][0]
        self.assertEqual(cycle_data["num_properties"], 5)
        self.assertEqual(cycle_data["num_taxlots"], 3)

        # viewer cannot see owners
        self.client.login(**self.child_viewer_user_details)
        response = self.client.get(reverse_lazy("api:v3:organizations-list"))

        data = response.json()["organizations"][0]
        self.assertEqual(len(data["owners"]), 0)
        cycle_data = data["cycles"][0]
        self.assertEqual(cycle_data["num_properties"], 5)
        self.assertEqual(cycle_data["num_taxlots"], 3)

    def _set_credentials(self, org, credentials):
        # the secrets (all but the Audit Template user) are stored encrypted
        for key, value in credentials.items():
            setattr(org, key, value if key == "audit_template_user" else encrypt_secret(value))
        org.save()

    def _get_stored_credentials(self, org):
        """Return the organization's saved credentials, with the secrets decrypted"""
        org.refresh_from_db()
        return {
            key: getattr(org, key) if key == "audit_template_user" else decrypt_secret(getattr(org, key))
            for key in ORGANIZATION_CREDENTIALS
        }

    def _get_organizations(self):
        """Return the organizations of the list endpoint (for the logged-in user) by ID"""
        response = self.client.get(reverse_lazy("api:v3:organizations-list"))
        self.assertEqual(response.status_code, 200)
        return {org["id"]: org for org in response.json()["organizations"]}

    def _get_organization(self, org):
        response = self.client.get(reverse_lazy("api:v3:organizations-detail", args=[org.pk]))
        self.assertEqual(response.status_code, 200)
        return response.json()["organization"]

    def _create_sub_org(self):
        """
        Create a sub-organization with credentials, of which the parent organization's root owner is a member of a child
        access level instance (and, as an owner of the parent organization, can save its settings)
        """
        sub_org_owner_details = {"username": "sub_org_owner@demo.com", "password": "test_pass"}
        sub_org, _, _ = create_organization(User.objects.create_user(**sub_org_owner_details), "sub")
        sub_org.parent_org = self.org
        sub_org.access_level_names = ["root", "child"]
        sub_org.save()
        sub_org_child_level_instance = sub_org.add_new_access_level_instance(sub_org.root.id, "sub child")
        sub_org.add_member(self.root_owner_user, sub_org_child_level_instance.id, ROLE_MEMBER)
        self._set_credentials(sub_org, ORGANIZATION_CREDENTIALS)
        return sub_org, sub_org_owner_details

    def test_credentials_are_only_returned_to_root_users(self):
        self._set_credentials(self.org, ORGANIZATION_CREDENTIALS)
        root_viewer_user_details = {"username": "root_viewer@demo.com", "password": "test_pass"}
        self.org.add_member(User.objects.create_user(**root_viewer_user_details), self.org.root.id, ROLE_VIEWER)
        outside_superuser_details = {"username": "outside_superuser@demo.com", "password": "test_pass"}
        User.objects.create_superuser(email="outside_superuser@demo.com", **outside_superuser_details)

        for user_details, expected_credentials in (
            # the credentials reach all of the organization's data in other services (e.g., any of its Audit Template
            # submissions), so users of a child access level instance, of any role, do not receive them
            (self.child_viewer_user_details, BLANK_ORGANIZATION_CREDENTIALS),
            (self.child_member_user_details, BLANK_ORGANIZATION_CREDENTIALS),
            # users of the root access level instance, of any role, and superusers (even of other organizations) do
            (root_viewer_user_details, ORGANIZATION_CREDENTIALS),
            (self.root_member_user_details, ORGANIZATION_CREDENTIALS),
            (self.root_owner_user_details, ORGANIZATION_CREDENTIALS),
            (outside_superuser_details, ORGANIZATION_CREDENTIALS),
        ):
            with self.subTest(user=user_details["username"]):
                self.client.login(**user_details)
                for org in (self._get_organization(self.org), self._get_organizations()[self.org.pk]):
                    self.assertEqual({key: org[key] for key in ORGANIZATION_CREDENTIALS}, expected_credentials)

    def test_credentials_of_sub_orgs_are_only_returned_to_their_root_users(self):
        sub_org, sub_org_owner_details = self._create_sub_org()
        self._set_credentials(self.org, ORGANIZATION_CREDENTIALS)

        # an owner of the parent organization who is a member of a child access level instance of the sub-organization
        # receives the parent organization's credentials, but not the sub-organization's, in either of its listings
        self.login_as_root_owner()
        organizations = self._get_organizations()
        parent_org = organizations[self.org.pk]
        self.assertEqual({key: parent_org[key] for key in ORGANIZATION_CREDENTIALS}, ORGANIZATION_CREDENTIALS)
        for org in (parent_org["sub_orgs"][0], organizations[sub_org.pk], self._get_organization(sub_org)):
            self.assertEqual(org["id"], sub_org.pk)
            self.assertEqual({key: org[key] for key in ORGANIZATION_CREDENTIALS}, BLANK_ORGANIZATION_CREDENTIALS)

        # the sub-organization's root owner does
        self.client.login(**sub_org_owner_details)
        for org in (self._get_organizations()[sub_org.pk], self._get_organization(sub_org)):
            self.assertEqual({key: org[key] for key in ORGANIZATION_CREDENTIALS}, ORGANIZATION_CREDENTIALS)

    def test_save_settings_only_changes_credentials_for_root_users(self):
        sub_org, sub_org_owner_details = self._create_sub_org()
        url = reverse_lazy("api:v3:organizations-save-settings", args=[sub_org.pk])
        stored_password = sub_org.audit_template_password
        new_credentials = {key: f"new-{value}" for key, value in ORGANIZATION_CREDENTIALS.items()}

        def save_settings(settings, status_code=200):
            response = self.client.put(url, json.dumps({"organization": settings}), content_type="application/json")
            self.assertEqual(response.status_code, status_code)

        # an owner of the parent organization who is a member of a child access level instance can save the
        # sub-organization's other settings with the blank credentials that they receive, without saving those
        self.login_as_root_owner()
        received_credentials = {key: self._get_organization(sub_org)[key] for key in ORGANIZATION_CREDENTIALS}
        self.assertEqual(received_credentials, BLANK_ORGANIZATION_CREDENTIALS)
        save_settings({"display_decimal_places": 3, **received_credentials})
        self.assertEqual(self._get_stored_credentials(sub_org), ORGANIZATION_CREDENTIALS)
        self.assertEqual(sub_org.audit_template_password, stored_password)
        self.assertEqual(sub_org.display_decimal_places, 3)
        # but is told that they cannot change or clear (with null) the credentials, and nothing is saved
        cleared_credentials = [(key, None) for key in ORGANIZATION_CREDENTIALS if key != "audit_template_user"]
        for changed_credential in [*new_credentials.items(), *cleared_credentials]:
            save_settings({"display_decimal_places": 4, **received_credentials, **dict([changed_credential])}, status_code=403)
            self.assertEqual(self._get_stored_credentials(sub_org), ORGANIZATION_CREDENTIALS)
            self.assertEqual(sub_org.display_decimal_places, 3)

        # the sub-organization's root owner can change them
        self.client.login(**sub_org_owner_details)
        received_credentials = {key: self._get_organization(sub_org)[key] for key in ORGANIZATION_CREDENTIALS}
        self.assertEqual(received_credentials, ORGANIZATION_CREDENTIALS)
        save_settings(new_credentials)
        self.assertEqual(self._get_stored_credentials(sub_org), new_credentials)

        # unchanged (decrypted) or omitted secrets are not encrypted again
        stored_secrets = {key: getattr(sub_org, key) for key in ORGANIZATION_CREDENTIALS if key != "audit_template_user"}
        save_settings(new_credentials)
        save_settings({key: value for key, value in new_credentials.items() if key != "audit_template_password"})
        self.assertEqual(self._get_stored_credentials(sub_org), new_credentials)
        self.assertEqual({key: getattr(sub_org, key) for key in stored_secrets}, stored_secrets)

        # and a blank password clears it
        save_settings({**new_credentials, "audit_template_password": ""})
        sub_org.refresh_from_db()
        self.assertEqual(sub_org.audit_template_password, "")


class AuthViewTests(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user, "my org")
        self.client.login(**user_details)

    def test_is_authorized_base(self):
        resp = self.client.get(reverse_lazy("api:v3:user-current"))
        pk = json.loads(resp.content)["pk"]
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[pk]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"actions": ["requires_owner", "can_invite_member"]}),
            content_type="application/json",
        )
        self.assertDictEqual(
            json.loads(resp.content),
            {
                "status": "success",
                "auth": {
                    "requires_owner": True,
                    "can_invite_member": True,
                },
            },
        )

    def test_is_authorized_parent_org_owner(self):
        other_user = User.objects.create(
            username="tester@be.com",
            email="tester@be.com",
        )
        other_org, _, _ = create_organization(other_user, "not my org")
        other_org.parent_org = self.org
        other_org.save()
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[self.user.id]) + "?organization_id=" + str(other_org.id),
            data=json.dumps({"actions": ["requires_owner", "can_invite_member"]}),
            content_type="application/json",
        )
        self.assertDictEqual(
            json.loads(resp.content),
            {
                "status": "success",
                "auth": {
                    "requires_owner": True,
                    "can_invite_member": True,
                },
            },
        )

    def test_is_authorized_not_in_org(self):
        other_user = User.objects.create(
            username="tester@be.com",
            email="tester@be.com",
        )
        other_org, _, _ = create_organization(other_user, "not my org")
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[self.user.pk]) + "?organization_id=" + str(other_org.id),
            data=json.dumps({"actions": ["requires_owner", "can_invite_member"]}),
            content_type="application/json",
        )
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "user does not exist"})

    def test_is_authorized_org_dne(self):
        """DNE == does not exist"""
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[self.user.pk]) + "?organization_id=" + "9999999",
            data=json.dumps({"actions": ["requires_owner", "can_invite_member"]}),
            content_type="application/json",
        )
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "organization does not exist"})

    def test_is_authorized_actions_dne(self):
        """DNE == does not exist"""
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[self.user.pk]) + "?organization_id=" + str(self.org.id),
            data=json.dumps(
                {
                    "organization_id": self.org.id,
                }
            ),
            content_type="application/json",
        )
        self.assertDictEqual(json.loads(resp.content), {"status": "error", "message": "no actions to check"})

    def test_is_authorized_unknown_action(self):
        resp = self.client.post(
            reverse_lazy("api:v3:user-is-authorized", args=[self.user.pk]) + "?organization_id=" + str(self.org.id),
            data=json.dumps({"actions": ["requires_owner", "not_an_action"]}),
            content_type="application/json",
        )
        self.assertDictEqual(resp.json(), {"status": "success", "auth": {"requires_owner": True, "not_an_action": False}})

    def test_set_default_organization(self):
        """test seed.views.accounts.set_default_organization"""
        org_user = OrganizationUser.objects.get(user=self.user)
        resp = self.client.put(
            reverse_lazy("api:v3:user-default-organization", args=[self.user.id]) + f"?organization_id={self.org.pk}",
            content_type="application/json",
        )
        self.assertDictEqual(
            json.loads(resp.content),
            {
                "status": "success",
                "user": {
                    "id": org_user.id,
                    "access_level_instance": {"id": self.org.root.id, "name": "root"},
                },
            },
        )
        # refresh the user
        u = User.objects.get(pk=self.user.pk)
        self.assertEqual(u.default_organization, self.org)

    def test__get_default_org(self):
        """test seed.views.main._get_default_org"""
        org_id, org_name, org_role, ali_name, ali_id, *_ = _get_default_org(self.user)

        # check standard case
        self.assertEqual(org_id, self.org.id)
        self.assertEqual(org_name, self.org.name)
        self.assertEqual(org_role, "owner")
        self.assertEqual(ali_name, "root")
        self.assertEqual(ali_id, self.org.root.id)

        # check that the default org was set
        u = User.objects.get(pk=self.user.pk)
        self.assertEqual(u.default_organization, self.org)

        # check that '' is returned for a user without an org
        other_user = User.objects.create(
            username="tester@be.com",
            email="tester@be.com",
        )
        org_id, org_name, org_role, ali_name, ali_id, *_ = _get_default_org(other_user)
        self.assertEqual(org_id, "")
        self.assertEqual(org_name, "")
        self.assertEqual(org_role, "")

        # check that the user is still in the default org, or update
        other_user.default_organization = self.org
        other_user.save()
        other_user = User.objects.get(pk=other_user.pk)
        self.assertEqual(other_user.default_organization, self.org)
        # _get_default_org should remove the user from the org and set the
        # next available org as default or set to ''
        org_id, org_name, org_role, ali_name, ali_id, *_ = _get_default_org(other_user)
        self.assertEqual(org_id, "")
        self.assertEqual(org_name, "")
        self.assertEqual(org_role, "")


class UserRoleAndAccessLevelInstanceValidationTests(TestCase):
    """Malformed requests to change a member's role or access level instance are rejected, not 500s"""

    def setUp(self):
        self.owner = User.objects.create_user(username="owner@demo.com", email="owner@demo.com", password="owner_passS1")
        self.org, _, _ = create_organization(self.owner, "my org")
        self.member = User.objects.create_user(username="member@demo.com", email="member@demo.com")
        self.org.add_member(self.member, self.org.root.id, ROLE_VIEWER)
        self.client.force_login(self.owner)

    def _put(self, action, pk, data):
        url = reverse_lazy(f"api:v3:user-{action}", args=[pk]) + f"?organization_id={self.org.id}"
        return self.client.put(url, data=json.dumps(data), content_type="application/json")

    def _member_org_user(self):
        return OrganizationUser.objects.get(user=self.member, organization=self.org)

    def test_role_rejects_missing_or_unknown_roles(self):
        for data in ({}, {"role": "admin"}, {"role": ["owner"]}, ["owner"]):
            with self.subTest(data=data):
                res = self._put("role", self.member.pk, data)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json(), {"status": "error", "message": "valid arguments for role are [viewer, member, owner]"})

        self.assertEqual(self._member_org_user().role_level, ROLE_VIEWER)

    def test_role_rejects_non_integer_user_ids(self):
        res = self._put("role", "abc", {"role": "member"})

        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json(), {"status": "error", "message": "no relationship to organization"})

    def test_role_for_superusers_who_are_not_members(self):
        superuser = User.objects.create_superuser(username="super@demo.com", email="super@demo.com", password="super_passS1")
        self.client.force_login(superuser)

        res = self._put("role", self.member.pk, {"role": "member"})

        # `get_organization` only accepts the requester's own organizations, so the requester is always a member
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self._member_org_user().role_level, ROLE_VIEWER)

    def test_access_level_instance_rejects_non_integer_ids(self):
        res = self._put("access-level-instance", "abc", {"access_level_instance_id": self.org.root.id})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json(), {"status": "error", "message": "No such user"})

        for access_level_instance_id in ("abc", [self.org.root.id], {"id": self.org.root.id}):
            with self.subTest(access_level_instance_id=access_level_instance_id):
                res = self._put("access-level-instance", self.member.pk, {"access_level_instance_id": access_level_instance_id})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json(), {"status": "error", "message": "No such access_level_instance"})

        self.assertEqual(self._member_org_user().access_level_instance_id, self.org.root.id)

    def test_access_level_instance_rejects_bodies_that_are_not_objects(self):
        for data in ([self.org.root.id], str(self.org.root.id)):
            with self.subTest(data=data):
                res = self._put("access-level-instance", self.member.pk, data)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json(), {"status": "error", "message": "Must be an `access_level_instance_id`"})
