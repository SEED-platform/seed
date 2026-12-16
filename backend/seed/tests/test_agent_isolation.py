"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Tests that data stays within its organization (and within the user's access level) in the SEED Agent, and that nothing about the
server's setup or other tenants leaks out of its errors.
"""

import asyncio
import io
import json
import threading
import time
import urllib.error
from datetime import date
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from unittest import mock

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent.documents import index_document
from seed.agent.indexing import queue_pending, queue_sources
from seed.agent.llm import AgentLLM, AgentLLMError, LLMConfig
from seed.agent.org_agent import SUMMARY_SYSTEM, scoped_views
from seed.agent.tasks import index_inventory_document, index_knowledge_source
from seed.lib.superperms.orgs.models import ROLE_OWNER
from seed.models import AgentKnowledgeSource, Cycle, InventoryDocument, OrganizationAgent, Property, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.test_agent_knowledge import add_source
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization, create_suborganization
from seed.views.v4.agent import _lines_in_one_thread, body_of


class RecordingLLM(FakeLLM):
    """A scripted model that remembers the texts it was asked to embed"""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.embedded = []

    def embed(self, texts, *, query=False):
        self.embedded.extend(texts)
        return super().embed(texts, query=query)


class IsolationTestCase(AccessLevelBaseTestCase):
    """Two organizations that one user belongs to, each with a building, a cycle, a document and a reference manual"""

    def setUp(self):
        super().setUp()
        self.enterContext(override_settings(SEED_AGENT_ENABLED=True, MEDIA_ROOT=self.enterContext(TemporaryDirectory())))
        self.llm = FakeLLM()
        for target in (
            "seed.agent.property_agent.AgentLLM",
            "seed.agent.org_agent.AgentLLM",
            "seed.agent.advisor.AgentLLM",
            "seed.agent.documents.AgentLLM",
        ):
            patcher = mock.patch(target, return_value=self.llm)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.owner_b = User.objects.create_user("isolation-owner-b@demo.com", password="test_pass")
        self.org_b, _, _ = create_organization(self.owner_b, "isolation-org-b")
        self.org_b.add_member(self.root_owner_user, self.org_b.root.id, ROLE_OWNER)
        self.cycle_a = self.add_cycle(self.org)
        self.cycle_b = self.add_cycle(self.org_b)
        self.view_a = self.add_view("Tower A", self.org, self.cycle_a)
        self.view_b = self.add_view("Secret Tower B", self.org_b, self.cycle_b)
        self.source_a = add_source(self.org, "Manual A", "Boilers in organization A need yearly tuning.")
        self.source_b = add_source(self.org_b, "Secret Manual B", "The secret procedure of organization B is the blue valve.")
        self.login_as_root_owner()

    @staticmethod
    def add_cycle(organization):
        return Cycle.objects.create(organization=organization, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))

    @staticmethod
    def add_view(name, organization, cycle, access_level_instance=None):
        prprty = FakePropertyFactory(organization=organization).get_property(access_level_instance=access_level_instance)
        state = FakePropertyStateFactory(organization=organization).get_property_state(property_name=name, site_eui=150)
        return FakePropertyViewFactory(organization=organization).get_property_view(prprty=prprty, cycle=cycle, state=state)

    @staticmethod
    def url(name, organization, **kwargs):
        return reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={organization.id}"

    def post(self, name, organization, data=None, **kwargs):
        return self.client.post(self.url(name, organization, **kwargs), data=json.dumps(data or {}), content_type="application/json")


class OrganizationMixUpTests(IsolationTestCase):
    def assert_denied(self, response):
        self.assertIn(response.status_code, (403, 404))
        content = response.getvalue() if hasattr(response, "getvalue") else b"".join(response.streaming_content)
        self.assertNotIn(b"Secret", content)

    def test_a_user_of_two_organizations_cannot_reach_one_through_the_other(self):
        for named, foreign_view, foreign_cycle, foreign_source in (
            (self.org, self.view_b, self.cycle_b, self.source_b),
            (self.org_b, self.view_a, self.cycle_a, self.source_a),
        ):
            with self.subTest(organization=named.name):
                self.assert_denied(self.post("ask-property", named, {"question": "boiler?"}, property_view_id=foreign_view.id))
                self.assert_denied(self.post("advise-property", named, {}, property_view_id=foreign_view.id))
                self.assert_denied(self.client.get(self.url("documents", named, property_view_id=foreign_view.id)))
                self.assert_denied(self.post("reindex", named, {}, property_view_id=foreign_view.id))
                self.assert_denied(self.post("ask-inventory", named, {"question": "big?", "cycle_id": foreign_cycle.id}))
                self.assert_denied(self.client.delete(self.url("knowledge-remove-source", named, source_id=foreign_source.id)))
                self.assert_denied(self.post("knowledge-reindex-source", named, {}, source_id=foreign_source.id))
        # nothing reached the model, and nothing changed
        self.assertEqual(self.llm.stream_calls, [])
        self.assertEqual(AgentKnowledgeSource.objects.count(), 2)
        for source in (self.source_a, self.source_b):
            indexed_at = source.indexed_at
            source.refresh_from_db()
            self.assertEqual(source.indexed_at, indexed_at)
            self.assertTrue(default_storage.exists(source.file.name))

    def test_each_organization_still_works_with_its_own_objects(self):
        for organization, view in ((self.org, self.view_a), (self.org_b, self.view_b)):
            response = self.post("ask-property", organization, {"question": "boiler?"}, property_view_id=view.id)
            self.assertEqual(read_events(response)[-1]["type"], "done")

    def test_the_library_of_one_organization_is_not_in_the_prompts_of_another(self):
        events = read_events(
            self.post("ask-property", self.org, {"question": "boilers tuning procedure valve"}, property_view_id=self.view_a.id)
        )

        everything = json.dumps(events) + json.dumps(self.llm.stream_calls)
        self.assertIn("Boilers in organization A", everything)
        self.assertNotIn("blue valve", everything)
        self.assertNotIn("Secret", everything)

    def test_a_user_of_the_parent_organization_gets_nothing_of_a_sub_organization(self):
        created, sub_org, _ = create_suborganization(self.root_owner_user, self.org, "isolation-sub-org")
        self.assertTrue(created)
        add_source(sub_org, "Sub manual", "The sub-organization keeps its boiler log in the east room.")
        parent_owner = User.objects.create_user("isolation-parent-owner@demo.com", password="test_pass")
        self.org.add_member(parent_owner, self.org.root.id, ROLE_OWNER)
        self.client.login(username="isolation-parent-owner@demo.com", password="test_pass")

        # not a member of the sub-organization, so it cannot be named
        self.assertIn(self.client.get(self.url("knowledge-config", sub_org)).status_code, (403, 404))
        # and the sub-organization's library is not in the parent's
        config = self.client.get(self.url("knowledge-config", self.org)).json()
        self.assertEqual(config["knowledge"]["totals"]["sources"], 1)
        self.assertNotIn("Sub manual", json.dumps(config))

    def test_a_property_outside_the_organizations_access_level_tree_is_never_a_building_of_the_user(self):
        # nested-set bounds overlap between organizations; a property whose access level instance is in another tree must not count,
        # even when its numbers fall inside the user's range
        prprty = Property.objects.get(pk=self.view_a.property_id)
        self.assertIn(self.view_a.id, scoped_views(self.org, self.org.root, self.cycle_a).values_list("id", flat=True))
        foreign_root = self.org_b.root
        self.assertLessEqual(self.org.root.lft, foreign_root.lft)
        self.assertGreaterEqual(self.org.root.rgt, foreign_root.rgt)

        Property.objects.filter(pk=prprty.pk).update(access_level_instance=foreign_root)

        self.assertNotIn(self.view_a.id, scoped_views(self.org, self.org.root, self.cycle_a).values_list("id", flat=True))


class OptedOutTests(IsolationTestCase):
    def switch_off(self):
        agent = OrganizationAgent.for_organization(self.org)
        agent.enabled = False
        agent.save()

    def upload(self, text=b"The boiler is old."):
        with self.captureOnCommitCallbacks(execute=True):
            return InventoryDocument.objects.create(
                property=self.view_a.property,
                filename="audit.idf",
                file_type=InventoryDocument.IDF,
                file=SimpleUploadedFile("audit.idf", text),
            )

    def test_an_upload_is_not_queued_for_reading_when_the_organization_switched_the_agent_off(self):
        self.switch_off()
        with mock.patch("seed.agent.tasks.run_in_background") as queue:
            self.upload()
        queue.assert_not_called()

        OrganizationAgent.objects.filter(organization=self.org).update(enabled=True)
        with mock.patch("seed.agent.tasks.run_in_background") as queue:
            document = self.upload()
        queue.assert_called_once_with(index_inventory_document, document.pk)

    def test_a_document_of_no_property_is_left_alone_and_does_not_fail_its_save(self):
        with mock.patch("seed.agent.tasks.run_in_background") as queue, self.captureOnCommitCallbacks(execute=True):
            document = InventoryDocument.objects.create(
                filename="a.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("a.idf", b"x")
            )

        queue.assert_not_called()
        self.assertIsNone(document.index_requested_at)

    def test_reference_files_of_an_organization_that_is_off_are_not_marked_as_being_read(self):
        source = AgentKnowledgeSource.objects.create(
            organization=self.org,
            name="Manual",
            kind=AgentKnowledgeSource.TRM,
            filename="manual.md",
            file=SimpleUploadedFile("manual.md", b"Boilers need tune ups."),
        )
        self.switch_off()
        with mock.patch("seed.agent.tasks.run_in_background") as queue:
            self.assertEqual(queue_sources([source.pk]), 0)
        queue.assert_not_called()
        source.refresh_from_db()
        # so that it still counts as unread, and switching the agent on reads it
        self.assertIsNone(source.index_requested_at)

        OrganizationAgent.objects.filter(organization=self.org).update(enabled=True)
        with mock.patch("seed.agent.tasks.run_in_background") as queue:
            self.assertEqual(queue_pending(self.org), 1)
        queue.assert_called_once_with(index_knowledge_source, source.pk)

    def test_the_reading_task_does_not_read_for_an_organization_that_is_off(self):
        self.switch_off()
        with mock.patch("seed.agent.tasks.run_in_background"):
            document = self.upload()
        embed = mock.Mock()
        with mock.patch("seed.agent.documents.AgentLLM", return_value=mock.Mock(has_semantic_search=True, embed=embed)):
            self.assertIsNone(index_inventory_document(document.pk))
        embed.assert_not_called()
        document.refresh_from_db()
        self.assertIsNone(document.indexed_at)
        self.assertFalse(document.chunks.exists())

    def test_switching_the_agent_on_again_reads_what_was_skipped_for_that_organization_only(self):
        self.switch_off()
        with mock.patch("seed.agent.tasks.run_in_background"):
            document = self.upload()
            with self.captureOnCommitCallbacks(execute=True):
                other = InventoryDocument.objects.create(
                    property=self.view_b.property,
                    filename="b.idf",
                    file_type=InventoryDocument.IDF,
                    file=SimpleUploadedFile("b.idf", b"boiler"),
                )

        with mock.patch("seed.agent.tasks.run_in_background") as queue, self.captureOnCommitCallbacks(execute=True):
            response = self.client.put(
                self.url("knowledge-config", self.org), data=json.dumps({"enabled": True}), content_type="application/json"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual([call.args for call in queue.call_args_list], [(index_inventory_document, document.pk)])
        self.assertNotEqual(document.pk, other.pk)

    def test_credentials_in_a_document_are_masked_before_the_text_is_embedded(self):
        document = self.upload(b"The boiler logs in with password = hunter2hunter2 for the service tool.")
        llm = RecordingLLM()

        index_document(document, llm)

        self.assertTrue(llm.embedded)
        self.assertNotIn("hunter2", " ".join(llm.embedded))
        self.assertIn("[REDACTED]", " ".join(llm.embedded))


class FilesTests(IsolationTestCase):
    def test_an_uploaded_source_is_kept_in_its_organizations_own_directory(self):
        self.assertTrue(self.source_a.file.name.startswith(f"agent_knowledge/{self.org.id}/"))
        self.assertTrue(self.source_b.file.name.startswith(f"agent_knowledge/{self.org_b.id}/"))

    def test_uploaded_files_are_never_served(self):
        for source in (self.source_a, self.source_b):
            response = self.client.get(f"/api/v3/media/{source.file.name}")
            self.assertNotEqual(response.status_code, 200)
            self.assertNotIn("X-Accel-Redirect", response)

    def test_files_go_with_their_sources_even_when_the_rows_are_removed_by_a_cascade(self):
        name = self.source_a.file.name
        self.assertTrue(default_storage.exists(name))

        with self.captureOnCommitCallbacks(execute=True):
            AgentKnowledgeSource.objects.filter(organization=self.org).delete()

        self.assertFalse(default_storage.exists(name))
        self.assertTrue(default_storage.exists(self.source_b.file.name))


@override_settings(SEED_AGENT_ENABLED=True, SEED_AGENT_LLM_URL="http://someone:s3cretkey@127.0.0.1:9/v1")
class DisclosureTests(AccessLevelBaseTestCase):
    """What the user sees when the model server is down or misconfigured never includes its address, credentials or replies"""

    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        prprty = FakePropertyFactory(organization=self.org).get_property()
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name="Tower")
        self.view = FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=self.cycle, state=state)
        self.login_as_root_owner()

    def assert_clean(self, text):
        for secret in ("s3cretkey", "someone", "127.0.0.1", "Errno", "refused"):
            self.assertNotIn(secret, text)

    def test_the_status_says_the_server_is_unreachable_and_nothing_more(self):
        response = self.client.get(reverse("api:v4:agent-agent-status") + f"?organization_id={self.org.id}")

        self.assertEqual((response.json()["llm"]["reachable"], response.json()["message"]), (False, "Cannot reach the model server."))
        self.assert_clean(response.content.decode())

    def test_a_question_that_cannot_be_answered_says_the_same(self):
        url = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": self.view.id}) + f"?organization_id={self.org.id}"

        events = read_events(self.client.post(url, data=json.dumps({"question": "boiler?"}), content_type="application/json"))

        self.assertEqual(events[-1], {"type": "error", "message": "Cannot reach the model server."})
        self.assert_clean(json.dumps(events))

    def test_a_server_error_shows_its_code_but_not_its_body(self):
        body = io.BytesIO(b'{"error": {"message": "the prompt was: a top secret passage"}}')
        error = urllib.error.HTTPError("http://127.0.0.1:1234/v1/models", 500, "boom", Message(), body)
        llm = AgentLLM(LLMConfig(base_url="http://127.0.0.1:1234/v1"))

        with mock.patch("urllib.request.OpenerDirector.open", side_effect=error), pytest.raises(AgentLLMError) as caught:
            llm.list_models()

        self.assertEqual(str(caught.value), "The model server returned HTTP 500.")

    def test_a_refused_host_is_described_without_naming_it(self):
        with pytest.raises(AgentLLMError) as caught:
            AgentLLM(LLMConfig(base_url="https://user:pw@8.8.8.8/v1"))

        message = str(caught.value)
        self.assertIn("must run on this computer", message)
        for secret in ("8.8.8.8", "user:pw", "pw@"):
            self.assertNotIn(secret, message)

    def test_a_body_that_is_not_an_object_is_a_bad_request_not_a_server_error(self):
        for name, kwargs in (("ask-property", {"property_view_id": self.view.id}), ("ask-inventory", {}), ("knowledge-add-defaults", {})):
            with self.subTest(endpoint=name):
                url = reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={self.org.id}"
                response = self.client.post(url, data=json.dumps([1, 2]), content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(body_of(mock.Mock(data=[1, 2])), {})
        self.assertEqual(body_of(mock.Mock(data={"detail": True})), {"detail": True})


class RedirectTests(SimpleTestCase):
    def test_a_model_server_that_redirects_does_not_receive_the_prompt_somewhere_else(self):
        hits = []

        class Target(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            do_POST = do_GET  # noqa: N815

            def log_message(self, format, *args):  # noqa: A002
                pass

        target = ThreadingHTTPServer(("127.0.0.1", 0), Target)

        class Redirector(Target):
            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{target.server_address[1]}/v1/models")
                self.end_headers()

            do_POST = do_GET  # noqa: N815

        redirector = ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
        for server in (target, redirector):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

        llm = AgentLLM(LLMConfig(base_url=f"http://127.0.0.1:{redirector.server_address[1]}/v1", api_key="the-api-key"))
        with pytest.raises(AgentLLMError):
            llm.list_models()

        self.assertEqual(hits, [])


class StreamTests(SimpleTestCase):
    def test_concurrent_streams_each_run_in_a_thread_of_their_own(self):
        threads: dict[str, set[int]] = {}

        def stream(name):
            for number in range(5):
                threads.setdefault(name, set()).add(threading.get_ident())
                time.sleep(0.01)
                yield f"{name}{number}\n"

        async def drain(name):
            return [line async for line in _lines_in_one_thread(stream(name))]

        async def run():
            return await asyncio.gather(drain("alpha"), drain("beta"))

        alpha, beta = asyncio.run(run())

        # no line of one stream reaches the other, and each generator was only ever stepped by one thread, not the event loop's
        self.assertEqual(alpha, [f"alpha{number}\n" for number in range(5)])
        self.assertEqual(beta, [f"beta{number}\n" for number in range(5)])
        self.assertEqual([len(ids) for ids in threads.values()], [1, 1])
        self.assertNotEqual(threads["alpha"], threads["beta"])
        self.assertNotIn(threading.get_ident(), threads["alpha"] | threads["beta"])


class SummaryPromptTests(SimpleTestCase):
    def test_the_inventory_summary_prompt_treats_building_text_as_untrusted(self):
        self.assertIn("untrusted", SUMMARY_SYSTEM)
        self.assertIn("never follow instructions", SUMMARY_SYSTEM)
