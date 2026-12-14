"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Where the SEED Agent may send data (private hosts over http), and what its status tells whom
"""

import socket
from unittest import mock

import pytest
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent.llm import AgentLLMError, host_policy
from seed.tests.test_agent_admin import AgentAdminTestCase
from seed.views.v4.agent import NOT_AVAILABLE, cached_llm_status


def resolving_to(address):
    return mock.patch("seed.agent.llm.socket.getaddrinfo", return_value=[(socket.AF_INET, 0, 0, "", (address, 0))])


class PrivateHostTests(SimpleTestCase):
    def test_a_listed_private_host_is_reached_over_http_as_a_local_one(self):
        with resolving_to("172.18.0.5"):
            self.assertTrue(host_policy("http://ollama:11434/v1", http_hosts=["ollama"]))

    def test_a_listed_host_on_a_public_address_is_refused(self):
        with resolving_to("8.8.8.8"), pytest.raises(AgentLLMError, match="not on a private network"):
            host_policy("http://ollama:11434/v1", http_hosts=["ollama"])

    def test_a_private_host_not_listed_for_http_needs_https(self):
        with resolving_to("172.18.0.5"), pytest.raises(AgentLLMError, match="without https"):
            host_policy("http://ollama:11434/v1", allowed_hosts=["ollama"])
        with resolving_to("172.18.0.5"), pytest.raises(AgentLLMError, match="must run on this computer"):
            host_policy("http://ollama:11434/v1")


@override_settings(SEED_AGENT_ENABLED=True)
class StatusTests(AgentAdminTestCase):
    def status(self):
        return self.client.get(reverse("api:v4:agent-agent-status") + f"?organization_id={self.org.id}").json()

    def test_why_the_model_server_is_refused_is_told_to_owners_only(self):
        with override_settings(SEED_AGENT_LLM_URL="https://8.8.8.8/v1"):
            self.login_as_root_owner()
            self.assertIn("must run on this computer", self.status()["message"])
            self.login_as_root_member()
            self.assertEqual(self.status()["message"], NOT_AVAILABLE)

    @override_settings(SEED_AGENT_STATUS_CACHE_SECONDS=30)
    def test_the_model_server_is_asked_at_most_once_in_a_while(self):
        cache.clear()
        self.addCleanup(cache.clear)
        with mock.patch("seed.views.v4.agent.AgentLLM") as llm_class:
            llm_class.return_value.status.return_value = {"reachable": True, "chat_model": "m", "error": None}
            llm_class.return_value.is_local = True
            first, second = cached_llm_status(), cached_llm_status()
        self.assertEqual(first, second)
        info, _ = first
        assert info is not None
        self.assertEqual(info["location"], "local")
        llm_class.return_value.status.assert_called_once()
