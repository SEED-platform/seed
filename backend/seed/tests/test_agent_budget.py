"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

A monthly token budget per organization, set by superusers: owners are warned at 80%, and the agent refuses at 100%
"""

import json
from datetime import timedelta

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.llm import AgentBudgetExceededError, AgentLLM, LLMConfig
from seed.agent.metering import UsageMeter, budget_status, month_start, spent_this_month
from seed.models import AgentUsage, OrganizationAgent
from seed.tests.test_agent import read_events
from seed.tests.test_agent_admin import AgentAdminTestCase


@override_settings(SEED_AGENT_ENABLED=True)
class BudgetTests(AgentAdminTestCase):
    def spend(self, tokens, *, when=None):
        usage = AgentUsage.objects.create(organization=self.org, feature=AgentUsage.PROPERTY_QUESTION, prompt_tokens=tokens, chat_calls=1)
        if when is not None:
            AgentUsage.objects.filter(pk=usage.pk).update(created=when)

    def set_budget(self, budget):
        OrganizationAgent.objects.update_or_create(organization=self.org, defaults={"monthly_token_budget": budget})

    def meter(self):
        return UsageMeter(self.org.id, None, AgentUsage.PROPERTY_QUESTION)

    def test_only_this_months_tokens_count(self):
        self.spend(700)
        self.spend(5000, when=month_start() - timedelta(minutes=1))
        self.assertEqual(spent_this_month(self.org.id), 700)

    def test_a_budget_is_spent_with_what_the_meter_counted_so_far(self):
        meter = self.meter()
        self.assertFalse(meter.budget_spent())  # no budget, no limit

        self.set_budget(1000)
        self.spend(900)
        meter = self.meter()
        self.assertFalse(meter.budget_spent())
        meter.add_chat("model", 80, 30)
        self.assertTrue(meter.budget_spent())

    def test_a_metered_call_over_budget_is_refused_before_it_is_sent(self):
        self.set_budget(100)
        self.spend(100)
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:9/v1", embed_model="embed"), meter=self.meter())
        with pytest.raises(AgentBudgetExceededError, match="token budget"):
            llm.chat([{"role": "user", "content": "hi"}])
        with pytest.raises(AgentBudgetExceededError):
            llm.embed(["text"])

    # With the chat model named, the client doesn't ask a model server which to use, so the test needs none
    @override_settings(SEED_AGENT_CHAT_MODEL="test-model")
    def test_a_question_over_budget_says_so(self):
        self.set_budget(10)
        self.spend(10)
        self.login_as_root_owner()
        url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": self.root_view.id}) + f"?organization_id={self.org.id}"

        events = read_events(self.client.post(url, data=json.dumps({"question": "boiler?"}), content_type="application/json"))

        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("token budget for this month", events[-1]["message"])

    def test_owners_are_warned_at_80_percent(self):
        self.set_budget(1000)
        self.spend(800)
        self.login_as_root_owner()
        budget = self.client.get(self.url("config")).json()["budget"]
        self.assertEqual(budget, {"budget": 1000, "spent": 800, "share": 0.8, "warning": True, "exhausted": False})
        status = budget_status(OrganizationAgent.for_organization(self.org))
        assert status is not None
        self.assertTrue(status["warning"])

    def test_only_superusers_set_a_budget(self):
        self.login_as_root_owner()
        self.assertEqual(self.post("admin-organization", {"monthly_token_budget": 5}, organization_id=self.org.pk).status_code, 403)

        self.client.login(**self.superuser_details)
        response = self.post("admin-organization", {"monthly_token_budget": 250_000}, organization_id=self.org.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["budget"]["budget"], 250_000)
        for wrong in (-1, "lots", 1.5, True):
            self.assertEqual(self.post("admin-organization", {"monthly_token_budget": wrong}, organization_id=self.org.pk).status_code, 400)
        self.assertIsNone(self.post("admin-organization", {"monthly_token_budget": None}, organization_id=self.org.pk).json()["budget"])
        self.assertEqual(self.post("admin-organization", {}, organization_id=self.org.pk).status_code, 400)

    def test_the_admin_usage_lists_each_budget_and_this_months_tokens(self):
        self.set_budget(1000)
        self.spend(300)
        self.spend(50, when=timezone.now() - timedelta(days=40))
        self.client.login(**self.superuser_details)
        row = next(item for item in self.client.get(self.url("usage")).json()["organizations"] if item["id"] == self.org.id)
        self.assertEqual((row["monthly_token_budget"], row["spent_this_month"]), (1000, 300))
