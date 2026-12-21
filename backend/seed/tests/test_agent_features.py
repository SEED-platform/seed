"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

An owner switches parts of the SEED Agent on or off for the organization's members
"""

import json

from django.test import override_settings
from django.urls import reverse

from seed.models import OrganizationAgent
from seed.tests.test_agent_admin import AgentAdminTestCase

FEATURES = {"property_questions": True, "inventory_questions": True, "efficiency_advice": True}


@override_settings(SEED_AGENT_ENABLED=True)
class FeatureTests(AgentAdminTestCase):
    def agent_url(self, name, **kwargs):
        return reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={self.org.id}"

    def put_config(self, data):
        return self.client.put(self.url("config"), data=json.dumps(data), content_type="application/json")

    def ask(self, name, **kwargs):
        return self.client.post(self.agent_url(name, **kwargs), data=json.dumps({"question": "x"}), content_type="application/json")

    def test_every_feature_is_on_until_an_owner_switches_it_off(self):
        self.login_as_root_owner()
        self.assertEqual({key: self.client.get(self.url("config")).json()["agent"][key] for key in FEATURES}, FEATURES)

        response = self.put_config({"inventory_questions": False})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent"]["inventory_questions"], False)
        self.assertFalse(OrganizationAgent.for_organization(self.org).inventory_questions)
        status = self.client.get(self.agent_url("agent-status")).json()
        self.assertEqual(status["features"], {**FEATURES, "inventory_questions": False})

    def test_a_feature_that_is_off_is_not_found(self):
        self.login_as_root_owner()
        self.put_config({"property_questions": False, "inventory_questions": False, "efficiency_advice": False})

        for response in (
            self.ask("ask-property", property_view_id=self.root_view.id),
            self.ask("advise-property", property_view_id=self.root_view.id),
            self.ask("ask-inventory"),
        ):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["message"], "This part of the SEED Agent is switched off for the organization.")
        # the documents of a property are still listed
        self.assertEqual(self.client.get(self.agent_url("documents", property_view_id=self.root_view.id)).status_code, 200)

    def test_only_owners_switch_features_and_only_to_true_or_false(self):
        self.login_as_root_member()
        self.assertEqual(self.put_config({"efficiency_advice": False}).status_code, 403)
        self.login_as_root_owner()
        self.assertEqual(self.put_config({"efficiency_advice": "no"}).status_code, 400)
        self.assertTrue(OrganizationAgent.for_organization(self.org).efficiency_advice)

    def test_a_switched_off_agent_has_no_features_to_show(self):
        self.login_as_root_owner()
        self.put_config({"enabled": False})
        status = self.client.get(self.agent_url("agent-status")).json()
        self.assertEqual((status["enabled"], status["features"]), (False, None))
