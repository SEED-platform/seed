"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

A monthly token budget per organization, set by superusers: owners are warned at 80%, and the agent refuses at 100%. And a
monthly limit in US dollars for all organizations together, set by the server's administrator.
"""

import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.llm import AgentBudgetExceededError, AgentLLM, LLMConfig
from seed.agent.metering import UsageMeter, budget_status, month_start, server_budget_status, spent_this_month
from seed.models import AgentUsage, OrganizationAgent
from seed.test_helpers.fake import FakeCycleFactory, FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import read_events
from seed.tests.test_agent_admin import AgentAdminTestCase
from seed.tests.test_agent_metering import ScriptedModelServer
from seed.utils.organizations import create_organization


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


# $1 per million tokens in and $5 per million out, so 1,000,000 of each cost $6
@override_settings(
    SEED_AGENT_ENABLED=True,
    SEED_AGENT_MONTHLY_BUDGET_USD=10.0,
    SEED_AGENT_INPUT_PRICE_USD=1.0,
    SEED_AGENT_OUTPUT_PRICE_USD=5.0,
)
class ServerBudgetTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.other_org, _, _ = create_organization(self.root_owner_user, "another organization")

    def spend(self, organization, *, prompt=0, completion=0, embedding=0):
        return AgentUsage.objects.create(
            organization=organization,
            feature=AgentUsage.PROPERTY_QUESTION,
            prompt_tokens=prompt,
            completion_tokens=completion,
            embedding_tokens=embedding,
            chat_calls=1,
        )

    def meter(self):
        return UsageMeter(self.org.id, None, AgentUsage.PROPERTY_QUESTION)

    def test_the_spending_of_all_organizations_this_month_counts_at_the_prices(self):
        self.spend(self.org, prompt=1_000_000, completion=1_000_000)
        self.spend(self.other_org, embedding=2_000_000)
        old = self.spend(self.org, prompt=50_000_000)
        AgentUsage.objects.filter(pk=old.pk).update(created=month_start() - timedelta(minutes=1))

        self.assertEqual(server_budget_status(), {"budget": 10.0, "spent": 8.0, "share": 0.8, "warning": True, "exhausted": False})

    def test_another_organizations_spending_stops_this_one_before_a_call_is_sent(self):
        self.spend(self.other_org, completion=2_000_000)
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:9/v1", embed_model="embed"), meter=self.meter())
        with pytest.raises(AgentBudgetExceededError, match="server's spending limit"):
            llm.chat([{"role": "user", "content": "hi"}])
        with pytest.raises(AgentBudgetExceededError, match="server's spending limit"):
            llm.embed(["text"])

    def test_what_the_meter_counted_is_spent_before_and_after_it_is_recorded(self):
        self.spend(self.other_org, prompt=4_000_000)
        meter = self.meter()
        self.assertFalse(meter.server_budget_spent())
        meter.add_chat("model", 0, 1_000_000)
        self.assertFalse(meter.server_budget_spent())
        meter.record()
        self.assertFalse(meter.server_budget_spent())
        meter.add_chat("model", 1_000_000, 0)
        self.assertTrue(meter.server_budget_spent())

    def test_an_organizations_own_budget_still_applies(self):
        OrganizationAgent.objects.update_or_create(organization=self.org, defaults={"monthly_token_budget": 100})
        self.spend(self.org, prompt=100)
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:9/v1", embed_model="embed"), meter=self.meter())
        with pytest.raises(AgentBudgetExceededError, match="organization has used its SEED Agent token budget"):
            llm.embed(["text"])

    @override_settings(SEED_AGENT_MONTHLY_BUDGET_USD=None)
    def test_there_is_no_limit_unless_one_is_set(self):
        self.spend(self.other_org, completion=900_000_000)
        self.assertFalse(self.meter().server_budget_spent())
        self.assertIsNone(server_budget_status())

    @override_settings(SEED_AGENT_CHAT_MODEL="test-model")
    def test_a_question_over_the_limit_says_so(self):
        self.spend(self.other_org, completion=2_000_000)
        self.login_as_root_owner()
        url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": self.root_view.id}) + f"?organization_id={self.org.id}"

        events = read_events(self.client.post(url, data=json.dumps({"question": "boiler?"}), content_type="application/json"))

        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("server's spending limit for this month", events[-1]["message"])

    def test_the_tokens_a_model_server_reports_add_up_to_the_limit_for_every_organization(self):
        """From the server's reply to the refusal, with nothing written to AgentUsage by the test"""
        # $0.10 in and $1.90 out: $2 a call, so the limit is five calls
        server = ScriptedModelServer(self, usage={"prompt_tokens": 100_000, "completion_tokens": 380_000})
        cycle = FakeCycleFactory(organization=self.other_org, user=self.root_owner_user).get_cycle()
        other_view = FakePropertyViewFactory(organization=self.other_org).get_property_view(
            prprty=FakePropertyFactory(organization=self.other_org).get_property(),
            cycle=cycle,
            state=FakePropertyStateFactory(organization=self.other_org).get_property_state(),
        )
        self.login_as_root_owner()

        def ask(organization, view):
            url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": view.id}) + f"?organization_id={organization.id}"
            return read_events(self.client.post(url, data=json.dumps({"question": "boiler?"}), content_type="application/json"))[-1]

        with override_settings(
            SEED_AGENT_LLM_URL=f"http://127.0.0.1:{server.server.server_address[1]}/v1",
            SEED_AGENT_CHAT_MODEL="chat-model",
            SEED_AGENT_EMBED_MODEL="",
        ):
            self.assertEqual(ask(self.org, self.root_view)["type"], "done")
            # A question makes one call or more, so the limit is reached within five
            last = next((event for event in (ask(self.org, self.root_view) for _ in range(5)) if event["type"] == "error"), None)
            assert last is not None, "the agent never refused"
            self.assertIn("server's spending limit", last["message"])
            self.assertEqual(len(server.requests), 5)

            self.assertIn("server's spending limit", ask(self.other_org, other_view)["message"])
            self.assertEqual(len(server.requests), 5)  # refused before a call
            self.assertEqual(sum(AgentUsage.objects.values_list("chat_calls", flat=True)), 5)

            with override_settings(SEED_AGENT_MONTHLY_BUDGET_USD=100.0):
                self.assertEqual(ask(self.other_org, other_view)["type"], "done")

    def test_only_superusers_see_the_spending(self):
        self.spend(self.other_org, completion=2_000_000)
        self.login_as_root_owner()
        self.assertEqual(self.client.get(self.url("usage")).status_code, 403)

        self.client.login(**self.superuser_details)
        self.assertEqual(
            self.client.get(self.url("usage")).json()["server_budget"],
            {"budget": 10.0, "spent": 10.0, "share": 1.0, "warning": True, "exhausted": True},
        )


class ServerBudgetSettingsTests(SimpleTestCase):
    """The settings are read once, when SEED starts, so each case starts Python again"""

    def start(self, **env):
        names = ("SEED_AGENT_MONTHLY_BUDGET_USD", "SEED_AGENT_INPUT_PRICE_USD", "SEED_AGENT_OUTPUT_PRICE_USD")
        code = f"from config.settings import common; print([getattr(common, name) for name in {names}])"
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=settings.BASE_DIR,
            env={**{name: value for name, value in os.environ.items() if name not in names}, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_limit_with_prices_starts_and_so_does_none(self):
        for env, expected in (
            ({}, "[None, None, None]"),
            ({"SEED_AGENT_MONTHLY_BUDGET_USD": ""}, "[None, None, None]"),
            (
                {"SEED_AGENT_MONTHLY_BUDGET_USD": "90", "SEED_AGENT_INPUT_PRICE_USD": "0.11", "SEED_AGENT_OUTPUT_PRICE_USD": "0.55"},
                "[90.0, 0.11, 0.55]",
            ),
        ):
            with self.subTest(env=env):
                result = self.start(**env)
                self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_a_limit_that_could_not_work_stops_seed_from_starting(self):
        prices = {"SEED_AGENT_INPUT_PRICE_USD": "1", "SEED_AGENT_OUTPUT_PRICE_USD": "5"}
        for env in (
            {"SEED_AGENT_MONTHLY_BUDGET_USD": "90"},
            {"SEED_AGENT_MONTHLY_BUDGET_USD": "90", "SEED_AGENT_INPUT_PRICE_USD": "1"},
            *({"SEED_AGENT_MONTHLY_BUDGET_USD": wrong, **prices} for wrong in ("$90", "-1", "nan", "inf")),
        ):
            with self.subTest(env=env):
                result = self.start(**env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured", result.stderr)
