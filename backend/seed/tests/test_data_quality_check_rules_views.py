"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from copy import deepcopy

from django.test import TestCase
from django.urls import reverse

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization
from seed.models.data_quality import DataQualityCheck, Rule
from seed.models.models import ASSESSED_RAW
from seed.tests.util import DataMappingBaseTestCase
from seed.utils.organizations import create_organization


class RuleViewTests(DataMappingBaseTestCase):
    def setUp(self):
        selfvars = self.set_up(ASSESSED_RAW)

        self.user, self.org, self.import_file, self.import_record, self.cycle = selfvars

        self.client.login(username="test_user@demo.com", password="test_pass", email="test_user@demo.com")

    def test_get_rules(self):
        url = reverse("api:v3:data_quality_check-rules-list", kwargs={"nested_organization_id": self.org.id})
        response = self.client.get(url)
        rules = json.loads(response.content)

        self.assertEqual(len(rules), 32)

        property_count = 0
        taxlot_count = 0
        for r in rules:
            if r["table_name"] == "PropertyState":
                property_count += 1
            elif r["table_name"] == "TaxLotState":
                taxlot_count += 1

        self.assertEqual(taxlot_count, 2)
        self.assertEqual(property_count, 20)

    def test_reset_rules(self):
        # Start with 1 Rule
        dq = DataQualityCheck.retrieve(self.org.id)
        dq.remove_all_rules()
        base_rule_info = {
            "field": "address_line_1",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": "Test Rule 1",
            "severity": Rule.SEVERITY_ERROR,
            "units": "",
        }
        dq.add_rule(base_rule_info)

        url = reverse("api:v3:data_quality_check-rules-reset", kwargs={"nested_organization_id": self.org.id})
        response = self.client.put(url)
        rules = json.loads(response.content)

        self.assertEqual(len(rules), 32)

        property_count = 0
        taxlot_count = 0
        for r in rules:
            if r["table_name"] == "PropertyState":
                property_count += 1
            elif r["table_name"] == "TaxLotState":
                taxlot_count += 1

        self.assertEqual(taxlot_count, 2)
        self.assertEqual(property_count, 20)

    def test_create_rule_using_org_id_to_establish_dq_check_relationship(self):
        # Ensure no address_line_2 rules exist by default beforehand
        dq = DataQualityCheck.retrieve(self.org.id)
        self.assertEqual(0, dq.rules.filter(field="address_line_2").count())

        base_rule_info = {
            "field": "address_line_2",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": "some random text",
            "severity": Rule.SEVERITY_ERROR,
            "units": "",
            "status_label": None,
        }

        url = reverse("api:v3:data_quality_check-rules-list", kwargs={"nested_organization_id": self.org.id})
        self.client.post(url, content_type="application/json", data=json.dumps(base_rule_info))

        dq = DataQualityCheck.retrieve(self.org.id)
        self.assertEqual(1, dq.rules.filter(field="address_line_2").count())

    def test_create_rule_validations(self):
        base_rule_info = {
            "field": "address_line_1",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": None,
            "severity": Rule.SEVERITY_VALID,
            "units": "",
            "status_label": None,
        }

        url = reverse("api:v3:data_quality_check-rules-list", kwargs={"nested_organization_id": self.org.id})
        res = self.client.post(url, content_type="application/json", data=json.dumps(base_rule_info))

        expected_message = "Label must be assigned when using 'Valid' Data Severity. Rule must not include or exclude an empty string. "
        self.assertTrue(expected_message in json.loads(res.content)["message"])

        # Disallow creation of new Goal Rules. Limit to the original hard coded list
        base_rule_info["table_name"] = "Goal"
        res = self.client.post(url, content_type="application/json", data=json.dumps(base_rule_info))

        expected_message = "Creating new Goal Rules has been disabled"
        self.assertTrue(expected_message in json.loads(res.content)["message"])

    def test_update_rule_status_label_validation(self):
        # Start with 1 Rule
        dq = DataQualityCheck.retrieve(self.org.id)
        dq.remove_all_rules()
        base_rule_info = {
            "field": "address_line_1",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": "Test Rule 1",
            "severity": Rule.SEVERITY_ERROR,
            "units": "",
        }
        dq.add_rule(base_rule_info)
        rule = dq.rules.get()

        # Send invalid update request that includes a label id from another org
        new_org, _, _ = create_organization(self.user, "test-organization-a")
        wrong_org_label_id = new_org.labels.first().id
        put_data = deepcopy(base_rule_info)
        put_data["status_label"] = wrong_org_label_id
        url = reverse("api:v3:data_quality_check-rules-detail", kwargs={"nested_organization_id": self.org.id, "pk": rule.id})
        res = self.client.put(url, content_type="application/json", data=json.dumps(put_data))

        self.assertEqual(res.status_code, 400)
        self.assertTrue(
            f"Label with ID {wrong_org_label_id} not found in organization, {self.org.id}." in json.loads(res.content)["status_label"]
        )

    def test_update_rule_valid_severity_label_validation(self):
        # Start with 1 Rule
        dq = DataQualityCheck.retrieve(self.org.id)
        dq.remove_all_rules()
        base_rule_info = {
            "field": "address_line_1",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": "Test Rule 1",
            "severity": Rule.SEVERITY_ERROR,
            "units": "",
        }
        dq.add_rule(base_rule_info)
        rule = dq.rules.get()

        # Send invalid update request
        put_data = deepcopy(base_rule_info)
        put_data["severity"] = Rule.SEVERITY_VALID
        put_data["status_label"] = None
        url = reverse("api:v3:data_quality_check-rules-detail", kwargs={"nested_organization_id": self.org.id, "pk": rule.id})
        res = self.client.put(url, content_type="application/json", data=json.dumps(put_data))

        self.assertEqual(res.status_code, 400)
        self.assertTrue("Label must be assigned when using 'Valid' Data Severity. " in json.loads(res.content)["message"])

        # Add label to rule and change severity to valid, then try to remove label
        rule.status_label = self.org.labels.first()
        rule.severity = Rule.SEVERITY_VALID
        rule.save()

        put_data_2 = deepcopy(base_rule_info)
        del put_data_2["severity"]  # don't update severity
        put_data_2["status_label"] = ""
        url = reverse("api:v3:data_quality_check-rules-detail", kwargs={"nested_organization_id": self.org.id, "pk": rule.id})
        res = self.client.put(url, content_type="application/json", data=json.dumps(put_data_2))

        self.assertEqual(res.status_code, 400)
        self.assertTrue("Label must be assigned when using 'Valid' Data Severity. " in json.loads(res.content)["message"])

    def test_update_rule_include_empty_text_match_validation(self):
        # Start with 1 Rule
        dq = DataQualityCheck.retrieve(self.org.id)
        dq.remove_all_rules()
        base_rule_info = {
            "field": "address_line_1",
            "table_name": "PropertyState",
            "enabled": True,
            "data_type": Rule.TYPE_STRING,
            "rule_type": Rule.RULE_TYPE_DEFAULT,
            "condition": Rule.RULE_INCLUDE,
            "required": False,
            "not_null": False,
            "min": None,
            "max": None,
            "text_match": "Test Rule 1",
            "severity": Rule.SEVERITY_ERROR,
            "units": "",
        }
        dq.add_rule(base_rule_info)
        rule = dq.rules.get()

        # Send invalid update request
        put_data = deepcopy(base_rule_info)
        put_data["text_match"] = None
        url = reverse("api:v3:data_quality_check-rules-detail", kwargs={"nested_organization_id": self.org.id, "pk": rule.id})
        res = self.client.put(url, content_type="application/json", data=json.dumps(put_data))

        self.assertEqual(res.status_code, 400)
        self.assertTrue("Rule must not include or exclude an empty string. " in json.loads(res.content)["message"])

        # Remove text_match and make condition NOT_NULL, then try making condition EXCLUDE
        rule.text_match = None
        rule.condition = Rule.RULE_NOT_NULL
        rule.save()

        put_data_2 = deepcopy(base_rule_info)
        del put_data_2["text_match"]  # don't update text_match
        put_data_2["condition"] = Rule.RULE_EXCLUDE
        url = reverse("api:v3:data_quality_check-rules-detail", kwargs={"nested_organization_id": self.org.id, "pk": dq.rules.get().id})
        res = self.client.put(url, content_type="application/json", data=json.dumps(put_data_2))

        self.assertEqual(res.status_code, 400)
        self.assertTrue("Rule must not include or exclude an empty string. " in json.loads(res.content)["message"])


class RuleViewAuthorizationTests(TestCase):
    def setUp(self):
        self.owner_details = {"username": "owner@demo.com", "password": "test_pass", "email": "owner@demo.com"}
        self.owner = User.objects.create_user(**self.owner_details)
        self.org, _, _ = create_organization(self.owner)
        # Viewing the rules creates the organization's data quality check and default rules
        DataQualityCheck.objects.filter(organization=self.org).delete()
        self.url = reverse("api:v3:data_quality_check-rules-list", kwargs={"nested_organization_id": self.org.id})

    def test_unauthorized_requests_do_not_create_a_check_or_rules(self):
        # Action & Assertion - anonymous
        response = self.client.get(self.url)
        self.assertIn(response.status_code, (401, 403))

        # Action & Assertion - a user of another organization
        other_details = {"username": "other@demo.com", "password": "test_pass", "email": "other@demo.com"}
        other_user = User.objects.create_user(**other_details)
        create_organization(other_user, "other org")
        self.client.login(**other_details)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)

        self.assertFalse(DataQualityCheck.objects.filter(organization=self.org).exists())
        self.assertFalse(Rule.objects.filter(data_quality_check__organization=self.org).exists())

        # Action & Assertion - a member's first visit initializes the rules
        self.client.login(**self.owner_details)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(DataQualityCheck.objects.filter(organization=self.org).exists())

    def test_missing_organization_and_non_integer_ids_are_not_found(self):
        # Set Up
        superuser_details = {"username": "super@demo.com", "password": "test_pass", "email": "super@demo.com"}
        User.objects.create_superuser(**superuser_details)
        self.client.login(**superuser_details)
        missing_org_id = Organization.objects.order_by("-id").first().id + 1

        # Action & Assertion - a superuser passes the permission check, but the organization does not exist
        missing_url = reverse("api:v3:data_quality_check-rules-list", kwargs={"nested_organization_id": missing_org_id})
        self.assertEqual(self.client.get(missing_url).status_code, 404)
        self.assertEqual(self.client.put(f"{missing_url}reset/").status_code, 404)
        self.assertFalse(DataQualityCheck.objects.filter(organization_id=missing_org_id).exists())

        # Action & Assertion - non-integer organization and rule IDs do not match the routes
        for url in [
            self.url.replace(f"/{self.org.id}/", "/abc/"),
            f"{self.url}abc/",
            reverse("api:v3:data_quality_checks-start", args=[self.org.id]).replace(f"/{self.org.id}/", "/abc/"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
