"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import io
from datetime import timedelta
from unittest import mock

import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from seed.agent.documents import index_document
from seed.agent.indexing import ALL, PENDING, documents_to_read, queue_documents, sources_to_read
from seed.agent.status import QUEUE_ALLOWANCE, STATUS_FAILED, STATUS_INDEXED, STATUS_PENDING, being_read, queued_mark, state, stuck_after
from seed.agent.tasks import index_inventory_document, index_knowledge_source
from seed.models import AgentKnowledgeSource, InventoryDocument, OrganizationAgent, User
from seed.test_helpers.fake import FakePropertyFactory
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


@override_settings(SEED_AGENT_ENABLED=True)
class IndexingTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.property = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.org.root)
        self.now = timezone.now()
        self.unread = self.document("unread.idf")
        self.read = self.document("read.idf", indexed_at=self.now)
        self.failed = self.document("failed.idf", index_error="The PDF could not be read.")
        self.reading = self.document("reading.idf", index_requested_at=self.now)
        self.stuck = self.document("stuck.idf", index_requested_at=self.now - stuck_after() - timedelta(minutes=1))
        self.drawing = self.document("plan.dxf", file_type=InventoryDocument.DXF)
        self.source = AgentKnowledgeSource.objects.create(organization=self.org, name="Manual", kind=AgentKnowledgeSource.TRM)

    def document(self, filename, organization=None, file_type=InventoryDocument.IDF, **fields):
        prprty = self.property if organization is None else FakePropertyFactory(organization=organization).get_property()
        document = InventoryDocument.objects.create(
            property=prprty, filename=filename, file_type=file_type, file=SimpleUploadedFile(filename, b"boiler")
        )
        InventoryDocument.objects.filter(pk=document.pk).update(**fields)
        document.refresh_from_db()
        return document

    def ids(self, queryset):
        return set(queryset.values_list("pk", flat=True))

    def test_a_read_that_never_finished_is_reported_as_failed(self):
        self.assertEqual(state(self.unread), (STATUS_PENDING, ""))
        self.assertEqual(state(self.read), (STATUS_INDEXED, ""))
        self.assertEqual(state(self.reading), (STATUS_PENDING, ""))
        status, error = state(self.stuck)
        self.assertEqual(status, STATUS_FAILED)
        self.assertIn("did not finish", error)

    def test_pending_is_what_was_never_read_failed_or_stuck_and_not_being_read(self):
        self.assertEqual(self.ids(documents_to_read(PENDING, organization=self.org)), {self.unread.pk, self.failed.pk, self.stuck.pk})
        self.assertEqual(
            self.ids(documents_to_read(ALL, organization=self.org)),
            {self.unread.pk, self.read.pk, self.failed.pk, self.stuck.pk},
        )

    def test_another_organization_and_one_with_the_agent_off_are_left_out(self):
        other_org, _, _ = create_organization(User.objects.create_user("indexing-other@demo.com", password="x"), "indexing-other")
        other = self.document("other.idf", organization=other_org)
        self.assertNotIn(other.pk, self.ids(documents_to_read(PENDING, organization=self.org)))
        self.assertIn(other.pk, self.ids(documents_to_read(PENDING)))

        OrganizationAgent.objects.filter(organization=other_org).update(enabled=False)
        self.assertNotIn(other.pk, self.ids(documents_to_read(PENDING)))

    def test_queueing_marks_the_request_and_clears_an_old_error(self):
        with mock.patch("seed.agent.tasks.run_in_background") as run:
            self.assertEqual(queue_documents([self.failed.pk]), 1)
        run.assert_called_once_with(index_inventory_document, self.failed.pk)
        self.failed.refresh_from_db()
        self.assertEqual(state(self.failed), (STATUS_PENDING, ""))
        # being read now, so not queued twice
        self.assertNotIn(self.failed.pk, self.ids(documents_to_read(ALL, organization=self.org)))

    def queue(self, document, *, waited):
        """Queue the document, as it is `waited` later with no task started"""
        with mock.patch("seed.agent.tasks.run_in_background"):
            queue_documents([document.pk])
        document.refresh_from_db()
        InventoryDocument.objects.filter(pk=document.pk).update(index_requested_at=document.index_requested_at - waited)
        document.refresh_from_db()

    def test_a_read_waiting_in_a_long_queue_is_not_lost_nor_queued_twice(self):
        self.queue(self.unread, waited=stuck_after() + timedelta(hours=1))
        self.assertEqual(state(self.unread), (STATUS_PENDING, ""))
        self.assertNotIn(self.unread.pk, self.ids(documents_to_read(ALL, organization=self.org)))

    def test_a_read_that_never_started_can_be_asked_for_again_in_the_end(self):
        self.queue(self.unread, waited=timedelta(days=1))
        self.assertEqual(state(self.unread)[0], STATUS_FAILED)
        self.assertIn(self.unread.pk, self.ids(documents_to_read(PENDING, organization=self.org)))

    def test_a_read_that_started_is_lost_after_the_time_limit_whenever_it_was_queued(self):
        self.queue(self.unread, waited=timedelta(0))
        with mock.patch("seed.agent.tasks.index_document") as read:
            index_inventory_document(self.unread.pk)
            # the worker reading it was lost, and the task delivered again meanwhile is not a second reader
            index_inventory_document(self.unread.pk)
        read.assert_called_once()
        self.unread.refresh_from_db()
        self.assertEqual(state(self.unread), (STATUS_PENDING, ""))

        started = self.unread.index_requested_at
        self.assertLessEqual(started, timezone.now())
        InventoryDocument.objects.filter(pk=self.unread.pk).update(index_requested_at=started - stuck_after())
        self.unread.refresh_from_db()
        self.assertEqual(state(self.unread)[0], STATUS_FAILED)
        self.assertIn(self.unread.pk, self.ids(documents_to_read(PENDING, organization=self.org)))

    def test_a_read_that_starts_ends_its_own_mark(self):
        self.queue(self.unread, waited=timedelta(0))
        with mock.patch("seed.agent.documents.AgentLLM", return_value=self.embedder(lambda: None)):
            self.assertEqual(index_inventory_document(self.unread.pk), "indexed")
        self.unread.refresh_from_db()
        self.assertIsNone(self.unread.index_requested_at)

    def test_a_read_asked_for_while_it_is_being_read_starts_no_second_one(self):
        started = timezone.now()
        InventoryDocument.objects.filter(pk=self.unread.pk).update(index_requested_at=started)

        with mock.patch("seed.agent.tasks.run_in_background") as run:
            self.assertEqual(queue_documents([self.unread.pk]), 0)

        run.assert_not_called()
        self.unread.refresh_from_db()
        self.assertEqual(self.unread.index_requested_at, started)

    def claim(self, *_):
        """Another worker starts to read the document, a moment from now"""
        InventoryDocument.objects.filter(pk=self.unread.pk).update(index_requested_at=timezone.now())

    def test_a_worker_that_claims_a_document_while_it_is_asked_for_again_keeps_it(self):
        def claimed_meanwhile():
            self.claim()
            return queued_mark()

        with (
            mock.patch("seed.agent.indexing.queued_mark", side_effect=claimed_meanwhile),
            mock.patch("seed.agent.tasks.run_in_background") as run,
            CaptureQueriesContext(connection) as queries,
        ):
            self.assertEqual(queue_documents([self.unread.pk]), 0)

        run.assert_not_called()
        self.unread.refresh_from_db()
        self.assertLessEqual(self.unread.index_requested_at, timezone.now())
        self.assertTrue(any("FOR UPDATE" in query["sql"] for query in queries))

    def test_a_queued_read_is_not_queued_twice(self):
        self.queue(self.unread, waited=timedelta(0))
        with mock.patch("seed.agent.tasks.run_in_background") as run:
            self.assertEqual(queue_documents([self.unread.pk]), 0)
        run.assert_not_called()

    def test_of_two_deliveries_at_once_only_one_reads(self):
        self.queue(self.unread, waited=timedelta(0))

        def claimed_meanwhile():
            condition = being_read()
            self.claim()
            return condition

        with (
            mock.patch("seed.agent.tasks.being_read", side_effect=claimed_meanwhile),
            mock.patch("seed.agent.tasks.index_document") as read,
        ):
            index_inventory_document(self.unread.pk)
        read.assert_not_called()

    def test_a_read_delivered_after_it_was_given_up_is_still_read(self):
        for late in (timedelta(minutes=5), timedelta(days=30)):
            with self.subTest(late=late), mock.patch("seed.agent.tasks.index_document") as read:
                InventoryDocument.objects.filter(pk=self.unread.pk).update(index_requested_at=None)
                self.queue(self.unread, waited=QUEUE_ALLOWANCE + late)
                index_inventory_document(self.unread.pk)
                read.assert_called_once()

    def test_a_read_skipped_because_the_agent_was_switched_off_waits_no_longer(self):
        self.queue(self.unread, waited=timedelta(0))
        OrganizationAgent.for_organization(self.org)
        OrganizationAgent.objects.filter(organization=self.org).update(enabled=False)
        self.assertIsNone(index_inventory_document(self.unread.pk))

        OrganizationAgent.objects.filter(organization=self.org).update(enabled=True)
        self.assertIn(self.unread.pk, self.ids(documents_to_read(PENDING, organization=self.org)))

    def embedder(self, during):
        """A model server whose embeddings run `during()`, as a large manual's take minutes"""

        def embed(texts, *, query=False):
            during()
            return np.zeros((len(texts), 4))

        return mock.Mock(has_semantic_search=True, embedding_id="test:embed", embed=embed)

    def test_a_read_is_not_queued_again_until_its_passages_are_embedded(self):
        with mock.patch("seed.agent.tasks.run_in_background"):
            queue_documents([self.unread.pk])
        self.unread.refresh_from_db()
        seen = {}

        def during():
            document = InventoryDocument.objects.get(pk=self.unread.pk)
            seen["state"] = state(document)
            seen["to_read"] = self.ids(documents_to_read(ALL, organization=self.org))

        with mock.patch("seed.agent.documents.AgentLLM", return_value=self.embedder(during)):
            index_inventory_document(self.unread.pk)

        # keyword search can use the passages already, but another reindex leaves the document to the job that is embedding it
        self.assertEqual(seen["state"], (STATUS_INDEXED, ""))
        self.assertNotIn(self.unread.pk, seen["to_read"])
        self.unread.refresh_from_db()
        self.assertIsNone(self.unread.index_requested_at)
        self.assertIn(self.unread.pk, self.ids(documents_to_read(ALL, organization=self.org)))

    def test_a_read_asked_for_while_embedding_is_not_ended_by_the_one_before_it(self):
        with mock.patch("seed.agent.tasks.run_in_background"):
            queue_documents([self.unread.pk])
        self.unread.refresh_from_db()
        asked = []

        def during():
            asked.append(timezone.now())
            InventoryDocument.objects.filter(pk=self.unread.pk).update(index_requested_at=asked[-1])

        index_document(self.unread, self.embedder(during))

        self.unread.refresh_from_db()
        self.assertEqual(self.unread.index_requested_at, asked[0])

    def test_the_command_queues_what_is_pending(self):
        out = io.StringIO()
        with mock.patch("seed.agent.tasks.run_in_background") as run:
            call_command("agent_index", stdout=out)
        queued = {call.args for call in run.call_args_list}
        self.assertEqual(
            queued,
            {(index_inventory_document, pk) for pk in (self.unread.pk, self.failed.pk, self.stuck.pk)}
            | {(index_knowledge_source, self.source.pk)},
        )
        self.assertIn("Queued 3 documents and 1 reference files.", out.getvalue())

    def test_the_command_takes_organizations_kinds_and_all(self):
        other_org, _, _ = create_organization(User.objects.create_user("indexing-cmd@demo.com", password="x"), "indexing-cmd")
        other = self.document("other.idf", organization=other_org)
        with mock.patch("seed.agent.tasks.run_in_background") as run:
            call_command("agent_index", "--org", str(other_org.pk), "--documents", "--all", stdout=io.StringIO())
        self.assertEqual([call.args for call in run.call_args_list], [(index_inventory_document, other.pk)])
        self.assertEqual(self.ids(sources_to_read(PENDING, organization=self.org)), {self.source.pk})

    def test_the_command_can_read_in_its_own_process(self):
        with mock.patch("seed.agent.tasks.index_knowledge_source") as task:
            call_command("agent_index", "--knowledge", "--sync", stdout=io.StringIO())
        task.assert_called_once_with(self.source.pk)

    def test_the_command_refuses_when_it_cannot_run(self):
        with self.assertRaisesMessage(CommandError, "No organization with id 987654321"):
            call_command("agent_index", "--org", "987654321")
        with override_settings(SEED_AGENT_ENABLED=False), self.assertRaisesMessage(CommandError, "not enabled"):
            call_command("agent_index")
