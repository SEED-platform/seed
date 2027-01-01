"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date, timedelta
from unittest import mock

import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.llm import AgentLLMError
from seed.agent.status import stuck_after
from seed.agent.tasks import index_inventory_document, index_knowledge_source
from seed.models import AgentKnowledgeSource, Cycle, InventoryDocument, OrganizationAgent, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


@override_settings(SEED_AGENT_ENABLED=True)
class AgentAdminTestCase(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.root_view = self.add_view("Root Tower", self.org.root)
        self.child_view = self.add_view("Child Annex", self.child_level_instance)
        other_owner = User.objects.create_user("admin-other@demo.com", password="test_pass")
        self.other_org, _, _ = create_organization(other_owner, "admin-other-org")
        patcher = mock.patch("seed.agent.tasks.run_in_background")
        self.queue = patcher.start()
        self.addCleanup(patcher.stop)

    def add_view(self, name, access_level_instance):
        prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=access_level_instance)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name=name)
        return FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def document(self, prprty, filename="audit.idf", file_type=InventoryDocument.IDF, **fields):
        document = InventoryDocument.objects.create(
            property=prprty, filename=filename, file_type=file_type, file=SimpleUploadedFile(filename, b"boiler")
        )
        InventoryDocument.objects.filter(pk=document.pk).update(**fields)
        return document

    def url(self, name, organization=None, **kwargs):
        url = reverse(f"api:v4:agent-knowledge-{name}", kwargs=kwargs)
        return url if name.startswith("admin") else f"{url}?organization_id={(organization or self.org).id}"

    def post(self, name, data=None, organization=None, **kwargs):
        return self.client.post(self.url(name, organization, **kwargs), data=json.dumps(data or {}), content_type="application/json")

    def queued(self):
        return {call.args for call in self.queue.call_args_list}


class OwnerReadingTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.unread = self.document(self.root_view.property, "unread.idf")
        self.read = self.document(self.root_view.property, "read.idf", indexed_at=timezone.now())
        self.failed = self.document(self.child_view.property, "failed.idf", index_error="The PDF could not be read.")
        self.stuck = self.document(
            self.root_view.property, "stuck.idf", index_requested_at=timezone.now() - stuck_after() - timedelta(minutes=1)
        )
        self.drawing = self.document(self.root_view.property, "plan.dxf", file_type=InventoryDocument.DXF)
        self.login_as_root_owner()

    def test_a_broker_outage_does_not_fail_the_request_and_leaves_the_documents_to_read_again(self):
        self.queue.side_effect = OSError("broker down")

        with self.assertLogs("seed.agent.indexing", level="ERROR") as logs:
            response = self.post("reindex-documents")

        self.assertEqual((response.status_code, response.json()), (202, {"queued": 0}))
        self.assertEqual(len(logs.records), 3)
        self.assertFalse(InventoryDocument.objects.filter(index_requested_at__isnull=False).exists())

        self.queue.side_effect = None
        self.assertEqual(self.post("reindex-documents").json(), {"queued": 3})

    def test_an_owner_reads_the_unread_documents_or_all_of_them(self):
        response = self.post("reindex-documents")
        self.assertEqual((response.status_code, response.json()), (202, {"queued": 3}))
        self.assertEqual(self.queued(), {(index_inventory_document, d.pk) for d in (self.unread, self.failed, self.stuck)})

        self.queue.reset_mock()
        InventoryDocument.objects.update(index_requested_at=None, index_error="")  # as if those reads had finished
        self.assertEqual(self.post("reindex-documents", {"mode": "all"}).json(), {"queued": 4})
        self.assertEqual(self.post("reindex-documents", {"mode": "everything"}).status_code, 400)

    def test_only_owners_start_reading_and_only_their_organizations(self):
        self.login_as_root_member()
        self.assertEqual(self.post("reindex-documents").status_code, 403)
        self.assertEqual(self.post("reindex-document", document_id=self.failed.pk).status_code, 403)
        self.assertEqual(self.post("reindex-library").status_code, 403)

        self.login_as_root_owner()
        other_document = self.document(FakePropertyFactory(organization=self.other_org).get_property(), "theirs.idf")
        self.assertEqual(self.post("reindex-document", document_id=other_document.pk).status_code, 404)
        self.assertIn(self.post("reindex-documents", organization=self.other_org).status_code, (403, 404))
        self.queue.assert_not_called()

    def test_an_owner_retries_one_document(self):
        response = self.post("reindex-document", document_id=self.failed.pk)
        self.assertEqual((response.status_code, response.json()), (202, {"queued": 1}))
        self.assertEqual(self.queued(), {(index_inventory_document, self.failed.pk)})
        self.assertEqual(self.post("reindex-document", document_id=self.drawing.pk).status_code, 400)

    def test_an_owner_reads_the_library_again(self):
        unread = AgentKnowledgeSource.objects.create(organization=self.org, name="Manual", kind=AgentKnowledgeSource.TRM)
        AgentKnowledgeSource.objects.create(organization=self.other_org, name="Theirs", kind=AgentKnowledgeSource.TRM)
        self.assertEqual(self.post("reindex-library").json(), {"queued": 1})
        self.assertEqual(self.queued(), {(index_knowledge_source, unread.pk)})

    def test_the_settings_say_how_reading_went(self):
        reading = self.client.get(self.url("config")).json()["reading"]

        self.assertEqual(reading["counts"], {"indexed": 1, "pending": 1, "failed": 2, "unsupported": 1})
        self.assertEqual(reading["in_progress"], 0)
        self.post("reindex-document", document_id=self.unread.pk)
        self.assertEqual(self.client.get(self.url("config")).json()["reading"]["in_progress"], 1)
        failed = {item["filename"]: item for item in reading["failed"]}
        self.assertEqual(set(failed), {"failed.idf", "stuck.idf"})
        self.assertEqual(failed["failed.idf"]["property_view_id"], self.child_view.pk)
        self.assertEqual(failed["failed.idf"]["property_name"], "Child Annex")
        self.assertIn("did not finish", failed["stuck.idf"]["error"])

    def test_a_member_lower_in_the_tree_sees_only_their_buildings_documents(self):
        self.login_as_child_member()
        reading = self.client.get(self.url("config")).json()["reading"]
        self.assertEqual(reading["counts"], {"indexed": 0, "pending": 0, "failed": 1, "unsupported": 0})
        self.assertNotIn("Root Tower", json.dumps(reading))


class SuperuserTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.client.login(**self.superuser_details)

    def test_the_admin_endpoints_are_for_superusers(self):
        self.login_as_root_owner()
        for response in (
            self.client.get(self.url("admin-config")),
            self.post("admin-test"),
            self.post("admin-reindex"),
            self.post("admin-organization", {"admin_disabled": True}, organization_id=self.org.pk),
            self.post("admin-organization-reindex", organization_id=self.org.pk),
        ):
            self.assertEqual(response.status_code, 403)
        self.queue.assert_not_called()

    @override_settings(SEED_AGENT_LLM_URL="http://user:secret@127.0.0.1:1234/v1", SEED_AGENT_API_KEY="sk-secret")
    def test_the_configuration_hides_secrets(self):
        with mock.patch("seed.agent.admin.AgentLLM") as llm_class:
            llm = llm_class.return_value
            llm.status.return_value = {
                "reachable": True,
                "chat_model": "chat",
                "embedding_model": "embed",
                "semantic_search": True,
                "error": None,
            }
            llm.is_local, llm.has_semantic_search, llm.embedding_id = True, True, "embed:local"
            response = self.client.get(self.url("admin-config"))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        shown = {row["name"]: row["value"] for row in data["settings"]}
        self.assertIs(shown["SEED_AGENT_WEATHER_ENABLED"], True)
        self.assertEqual(shown["SEED_AGENT_LLM_URL"], "http://127.0.0.1:1234/v1")
        self.assertEqual(shown["SEED_AGENT_API_KEY"], "set")
        self.assertNotIn("secret", response.content.decode())
        self.assertEqual((data["llm"]["location"], data["llm"]["embedding_id"]), ("local", "embed:local"))
        self.assertEqual(data["embeddings"], {"current": 0, "other_model": 0, "missing": 0})

    def test_the_configuration_says_why_the_model_server_is_refused(self):
        with override_settings(SEED_AGENT_LLM_URL="https://8.8.8.8/v1"):
            data = self.client.get(self.url("admin-config")).json()
        self.assertFalse(data["llm"]["reachable"])
        self.assertIn("must run on this computer", data["llm"]["error"])

    def test_the_connection_test_stops_at_the_first_failure(self):
        with mock.patch("seed.agent.admin.AgentLLM") as llm_class:
            llm = llm_class.return_value
            llm.is_local, llm.has_semantic_search = True, True
            llm.list_models.return_value = ["chat", "embed"]
            llm.chat_model.return_value = "chat"
            llm.embed.return_value = np.zeros((1, 768))
            llm.chat.return_value = "OK"
            steps = self.post("admin-test").json()["steps"]
            self.assertEqual(
                [(step["step"], step["ok"]) for step in steps],
                [("configuration", True), ("models", True), ("embedding", True), ("chat", True)],
            )
            self.assertEqual(steps[2]["detail"], "768 dimensions")

            llm.embed.side_effect = AgentLLMError("The model server returned HTTP 500.")
            steps = self.post("admin-test").json()["steps"]
        self.assertEqual([(step["step"], step["ok"]) for step in steps], [("configuration", True), ("models", True), ("embedding", False)])
        self.assertEqual(steps[-1]["detail"], "The model server returned HTTP 500.")
        llm.chat.assert_called_once()

    def test_a_superuser_reads_every_organizations_files(self):
        ours = self.document(self.root_view.property)
        theirs = self.document(FakePropertyFactory(organization=self.other_org).get_property(), "theirs.idf")
        source = AgentKnowledgeSource.objects.create(organization=self.other_org, name="Manual", kind=AgentKnowledgeSource.TRM)

        response = self.post("admin-reindex")
        self.assertEqual((response.status_code, response.json()), (202, {"documents": 2, "knowledge": 1}))
        self.assertEqual(
            self.queued(),
            {(index_inventory_document, ours.pk), (index_inventory_document, theirs.pk), (index_knowledge_source, source.pk)},
        )

        self.queue.reset_mock()
        InventoryDocument.objects.update(index_requested_at=None)
        response = self.post("admin-organization-reindex", {"mode": "all", "knowledge": False}, organization_id=self.other_org.pk)
        self.assertEqual(response.json(), {"documents": 1, "knowledge": 0})
        self.assertEqual(self.queued(), {(index_inventory_document, theirs.pk)})

    def test_a_superuser_switches_an_organization_off_for_its_owner_too(self):
        response = self.post("admin-organization", {"admin_disabled": True}, organization_id=self.org.pk)
        self.assertEqual(response.json(), {"enabled": True, "admin_disabled": True, "budget": None})
        self.assertFalse(OrganizationAgent.is_available(self.org))

        self.login_as_root_owner()
        put = self.client.put(self.url("config"), data=json.dumps({"enabled": True}), content_type="application/json")
        self.assertEqual(put.json()["agent"]["admin_disabled"], True)
        self.assertFalse(OrganizationAgent.is_available(self.org))
        status = self.client.get(reverse("api:v4:agent-agent-status") + f"?organization_id={self.org.id}").json()
        self.assertEqual(status["message"], "A SEED administrator switched the SEED Agent off.")
        # nothing of an organization switched off is read
        document = self.document(self.root_view.property)
        self.assertEqual(self.post("reindex-documents").json(), {"queued": 0})

        self.client.login(**self.superuser_details)
        with self.captureOnCommitCallbacks(execute=True):
            self.post("admin-organization", {"admin_disabled": False}, organization_id=self.org.pk)
        self.assertTrue(OrganizationAgent.is_available(self.org))
        self.assertIn((index_inventory_document, document.pk), self.queued())
        self.assertEqual(self.post("admin-organization", {"admin_disabled": "yes"}, organization_id=self.org.pk).status_code, 400)
        self.assertEqual(self.post("admin-organization", {"admin_disabled": True}, organization_id=987654321).status_code, 404)
