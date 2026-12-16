"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import io
import json
from datetime import date
from unittest import mock

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.signals import request_finished
from django.db import close_old_connections
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from pypdf import PdfWriter

from seed.agent.documents import read_pdf
from seed.agent.limits import StreamSlot, acquire_stream, hold_stream, release_stream, renew_stream
from seed.agent.tasks import index_inventory_document, index_knowledge_source
from seed.models import AgentKnowledgeSource, Cycle, InventoryDocument
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.util import AccessLevelBaseTestCase


def agent_rate(rate):
    rates = {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "agent": rate}
    return override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": rates})


def close_unread(response):
    """Close a response as a server does when the client has left; like Django's test client, without closing the test's database"""
    request_finished.disconnect(close_old_connections)
    try:
        response.close()
    finally:
        request_finished.connect(close_old_connections)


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
        close_unread(self.ask())
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.llm.stream_calls, [])  # neither answer was read


@override_settings(SEED_AGENT_MAX_STREAMS_PER_ORG=2)
class StreamSlotTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def take(self, organization_id=1) -> StreamSlot:
        slot = acquire_stream(organization_id)
        if slot is None:
            raise AssertionError("no slot was free")
        return slot

    def test_each_stream_holds_a_slot_of_its_own_up_to_the_limit(self):
        first = self.take()
        self.take()

        self.assertIsNone(acquire_stream(1))
        self.assertIsNotNone(acquire_stream(2))  # another organization's
        release_stream(first)
        self.assertIsNotNone(acquire_stream(1))

    def test_a_slot_expiring_does_not_forget_the_streams_that_hold_the_others(self):
        first, second = self.take(), self.take()
        cache.delete(first.key)  # as when its lease ran out

        self.assertIsNotNone(acquire_stream(1))  # takes the slot that expired
        self.assertIsNone(acquire_stream(1))  # the other is still held
        release_stream(second)
        self.assertIsNotNone(acquire_stream(1))

    @override_settings(SEED_AGENT_MAX_STREAMS_PER_ORG=1)
    def test_a_stream_cannot_release_a_slot_that_another_took_after_its_own_expired(self):
        old = self.take()
        cache.delete(old.key)
        new = self.take()

        release_stream(old)

        self.assertIsNone(acquire_stream(1))
        release_stream(new)
        self.assertIsNotNone(acquire_stream(1))

    @override_settings(SEED_AGENT_MAX_STREAMS_PER_ORG=0)
    def test_no_limit_means_no_slots_to_run_out_of(self):
        slots = [self.take() for _ in range(5)]

        release_stream(slots[0])

    @override_settings(SEED_AGENT_TIMEOUT_SECONDS=300)
    def test_a_slot_is_renewed_for_its_stream_only(self):
        slot = self.take()
        with mock.patch("seed.agent.limits.cache.touch") as touch:
            renew_stream(slot)
            touch.assert_called_once_with(slot.key, 600)

            touch.reset_mock()
            cache.set(slot.key, "another stream")
            renew_stream(slot)
            touch.assert_not_called()

    def test_a_stream_that_goes_on_renews_its_slot_as_the_events_come(self):
        slot = self.take()
        # started at 0 seconds, then events at 1 second and at 1,000, which is beyond a quarter of the lease
        clock = mock.Mock(monotonic=mock.Mock(side_effect=[0, 1, 1000, 1000]))
        with mock.patch("seed.agent.limits.time", clock), mock.patch("seed.agent.limits.renew_stream") as renew:
            events = list(hold_stream(slot, (event for event in [{"type": "token"}, {"type": "token"}])))

        self.assertEqual(len(events), 2)
        renew.assert_called_once_with(slot)

    def test_the_events_are_closed_with_the_stream(self):
        closed = []

        def events():
            try:
                yield {"type": "token"}
                yield {"type": "token"}
            finally:
                closed.append(True)

        held = hold_stream(self.take(), events())
        next(held)
        held.close()

        self.assertEqual(closed, [True])


def blank_pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class PdfPageLimitTests(SimpleTestCase):
    @override_settings(SEED_AGENT_MAX_PDF_PAGES=2)
    def test_only_the_first_pages_are_read(self):
        self.assertEqual([number for _, number in read_pdf(io.BytesIO(blank_pdf(5)))], [1, 2])


@override_settings(SEED_AGENT_ENABLED=True)
class IndexTimeLimitTests(AccessLevelBaseTestCase):
    def test_a_document_that_takes_too_long_is_marked_failed(self):
        prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.org.root)
        with mock.patch("seed.agent.tasks.run_in_background"):
            document = InventoryDocument.objects.create(
                property=prprty, filename="a.pdf", file_type=InventoryDocument.PDF, file=SimpleUploadedFile("a.pdf", blank_pdf(1))
            )
        with mock.patch("seed.agent.tasks.index_document", side_effect=SoftTimeLimitExceeded()):
            index_inventory_document(document.id)

        document.refresh_from_db()
        self.assertIn("took longer than", document.index_error)
        self.assertIsNone(document.indexed_at)

    def test_a_reference_file_that_takes_too_long_is_marked_failed(self):
        source = AgentKnowledgeSource.objects.create(organization=self.org, name="Manual", kind=AgentKnowledgeSource.TRM)
        with mock.patch("seed.agent.tasks.index_source", side_effect=SoftTimeLimitExceeded()):
            index_knowledge_source(source.id)

        source.refresh_from_db()
        self.assertIn("took longer than", source.index_error)
