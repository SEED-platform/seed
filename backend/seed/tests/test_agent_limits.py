"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from seed.models import Cycle
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.util import AccessLevelBaseTestCase


def agent_rate(rate):
    rates = {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "agent": rate}
    return override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": rates})


@override_settings(SEED_AGENT_ENABLED=True)
class AgentLimitTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.org.root)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name="Root Tower")
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=cycle, state=state)
        self.llm = FakeLLM()
        patcher = mock.patch("seed.agent.property_agent.AgentLLM", return_value=self.llm)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self):
        url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": self.view.id}) + f"?organization_id={self.org.id}"
        return self.client.post(url, data=json.dumps({"question": "boiler?"}), content_type="application/json")

    def test_questions_are_limited_per_user(self):
        with agent_rate("2/minute"):
            codes = [self.ask() for _ in range(3)]
            for response in codes[:2]:
                read_events(response)
            self.assertEqual([response.status_code for response in codes], [200, 200, 429])

    def test_no_rate_means_no_limit(self):
        with agent_rate(None):
            for _ in range(5):
                self.assertEqual(self.ask().status_code, 200)

    @override_settings(SEED_AGENT_MAX_STREAMS_PER_ORG=1)
    def test_an_organization_streams_a_limited_number_of_answers_at_once(self):
        first = self.ask()
        self.assertEqual(first.status_code, 200)

        busy = self.ask()
        self.assertEqual(busy.status_code, 429)
        self.assertIn("busy", busy.json()["message"])

        read_events(first)  # finishing the answer frees its slot
        self.assertEqual(self.ask().status_code, 200)

    @override_settings(SEED_AGENT_MAX_STREAMS_PER_ORG=1)
    def test_a_stream_closed_before_it_started_frees_its_slot(self):
        self.ask().close()
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.llm.stream_calls, [])  # neither answer was read
