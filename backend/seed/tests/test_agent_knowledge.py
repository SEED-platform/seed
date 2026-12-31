"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import io
import json
import tempfile
from pathlib import Path
from datetime import timedelta
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.documents import UnreadableDocumentError
from seed.agent.knowledge import (
    ALLOWED_EXTENSIONS,
    UnknownDefaultError,
    add_defaults,
    csv_pieces,
    default_sources,
    index_source,
    json_pieces,
    page_text_pieces,
    read_file_pieces,
    source_status,
    tkbl_pieces,
)
from seed.agent.llm import AgentLLMError
from seed.agent.property_agent import PropertyAgent
from seed.agent.retrieval import retrieve_reference
from seed.agent.tasks import index_knowledge_source, run_in_background
from seed.agent.usage import admin_usage, config_summary
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.models import (
    AgentKnowledgeChunk,
    AgentKnowledgeSource,
    BuildingFile,
    InventoryDocument,
    OrganizationAgent,
    User,
)
from seed.test_helpers.fake import FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization, create_suborganization

ALL_FEATURES_ON = {"property_questions": True, "inventory_questions": True, "efficiency_advice": True}


def add_source(organization, name, text, *, kind=AgentKnowledgeSource.TRM, filename="manual.md", llm=None, default_key=""):
    source = AgentKnowledgeSource.objects.create(
        organization=organization,
        name=name,
        kind=kind,
        default_key=default_key,
        filename=filename,
        file=SimpleUploadedFile(filename, text.encode()),
    )
    index_source(source, llm or FakeLLM())
    source.refresh_from_db()
    return source


class DefaultKnowledgeTests(SimpleTestCase):
    def test_the_tkbl_catalog_has_every_kind_of_entry(self):
        pieces = tkbl_pieces()
        titles = [piece.title for piece in pieces]

        self.assertGreater(len(pieces), 250)
        for prefix in ("BuildingSync EEM: ", "ESTCP project: ", "SFTool product: ", "Federal BPS: "):
            self.assertTrue(any(title.startswith(prefix) for title in titles), prefix)
        self.assertTrue(all(piece.text and len(piece.title) <= 255 for piece in pieces))
        # the federal BPS tables repeat each other's rows, which are kept once
        self.assertEqual(len({piece.text for piece in pieces}), len(pieces))

    def test_the_bundled_trm_keeps_its_page_numbers(self):
        pieces = default_sources()["nys-trm-v13"].read()

        self.assertGreater(len(pieces), 2000)
        pages = [piece.page for piece in pieces if piece.page is not None]
        self.assertEqual((min(pages), max(pages)), (1, 1167))
        self.assertTrue(any("Technical Resource Manual" in piece.text for piece in pieces if piece.page is not None and piece.page < 5))

    def test_the_defaults_on_offer(self):
        defaults = default_sources()
        self.assertEqual(set(defaults), {"tkbl", "nys-trm-v13"})
        self.assertEqual(defaults["tkbl"].kind, AgentKnowledgeSource.TKBL)
        self.assertEqual(defaults["nys-trm-v13"].kind, AgentKnowledgeSource.TRM)

    def test_files_in_the_defaults_directory_are_offered_too(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "CA-measures-lighting.json").write_text(json.dumps([{"name": "LED lamp", "savings": "10 kWh"}]))
            (Path(directory) / "notes.exe").write_bytes(b"ignored")
            with override_settings(SEED_AGENT_DEFAULT_KNOWLEDGE_DIR=directory):
                defaults = default_sources()
                self.assertEqual(set(defaults) - {"tkbl", "nys-trm-v13"}, {"file:CA-measures-lighting.json"})
                added = defaults["file:CA-measures-lighting.json"]
                self.assertEqual(added.kind, AgentKnowledgeSource.TRM)
                self.assertEqual([piece.title for piece in added.read()], ["LED lamp"])

    def test_page_markers_split_a_manual(self):
        pieces = page_text_pieces("front matter\f[page 1]\nfirst page\f[page 2]\nsecond page")
        self.assertEqual([(piece.page, piece.text) for piece in pieces], [(None, "front matter"), (1, "first page"), (2, "second page")])


class ReadingFilesTests(SimpleTestCase):
    def read(self, name, content):
        return read_file_pieces(name, io.BytesIO(content if isinstance(content, bytes) else content.encode()))

    def test_text_and_markdown(self):
        pieces = self.read("manual.md", "# Lighting\n\nLED fixtures save energy. " * 100)
        self.assertGreater(len(pieces), 2)
        self.assertTrue(all(piece.page is None and piece.title == "" for piece in pieces))

    def test_a_pdf_has_pages(self):
        with open("seed/tests/data/test-document.pdf", "rb") as handle:
            pieces = read_file_pieces("test-document.pdf", handle)
        self.assertEqual({piece.page for piece in pieces}, {1})

    def test_json_exports_have_one_entry_per_measure(self):
        data = {"version": "1", "measures": [{"name": "LED lighting", "savings": {"kWh": 100}}, {"id": "HVAC-9", "life": 15}]}
        pieces = json_pieces(data, "export")
        self.assertEqual([piece.title for piece in pieces], ["LED lighting", "HVAC-9"])
        self.assertIn("savings.kWh: 100", pieces[0].text)
        self.assertEqual([piece.title for piece in json_pieces([{"x": 1}], "export")], ["export #1"])
        self.assertEqual(len(self.read("export.json", json.dumps(data))), 2)

    def test_csv_rows_become_entries(self):
        pieces = csv_pieces("measure,savings,notes\nLED,10 kWh,\nChiller,5 kW,big\n,,\n", "measures")
        self.assertEqual([piece.title for piece in pieces], ["LED", "Chiller"])
        self.assertIn("savings: 5 kW", pieces[1].text)
        self.assertNotIn("notes", pieces[0].text)
        self.assertEqual([piece.title for piece in csv_pieces("a,b\n1,2\n", "table")], ["table row 1"])

    def test_unreadable_files(self):
        for name, content in (("bad.json", "{not json"), ("bad.pdf", "not a pdf")):
            with self.subTest(name=name), pytest.raises(UnreadableDocumentError, match=r"could not be read|not valid JSON"):
                self.read(name, content)

    def test_the_allowed_types(self):
        self.assertEqual(set(ALLOWED_EXTENSIONS), {"pdf", "docx", "txt", "md", "json", "csv"})


@override_settings(SEED_AGENT_ENABLED=True)
class KnowledgeIndexingTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("knowledge@demo.com", password="test_pass")
        self.org, _, _ = create_organization(user, "knowledge-org")
        self.other_org, _, _ = create_organization(user, "other-knowledge-org")

    def test_every_new_organization_gets_a_blank_agent(self):
        agent = self.org.agent
        self.assertEqual((agent.enabled, agent.use_reference_library), (True, True))
        self.assertFalse(AgentKnowledgeSource.objects.filter(organization=self.org).exists())
        success, sub_org, _ = create_suborganization(User.objects.get(username="knowledge@demo.com"), self.org, "sub-knowledge-org")
        self.assertTrue(success)
        self.assertTrue(OrganizationAgent.objects.filter(organization=sub_org).exists())

    def test_an_organization_without_an_agent_gets_one_when_needed(self):
        OrganizationAgent.objects.filter(organization=self.org).delete()
        self.assertTrue(OrganizationAgent.is_available(self.org))
        self.assertTrue(OrganizationAgent.objects.filter(organization=self.org).exists())
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertFalse(OrganizationAgent.is_available(self.org))

    def test_adding_defaults_is_once_per_organization(self):
        created, skipped = add_defaults(self.org, ["tkbl", "tkbl", "nys-trm-v13"])
        self.assertEqual(sorted(source.default_key for source in created), ["nys-trm-v13", "tkbl"])
        self.assertEqual(skipped, [])
        self.assertEqual(add_defaults(self.org, ["tkbl"]), ([], ["tkbl"]))
        # another organization gets its own copy
        other, _ = add_defaults(self.other_org, ["tkbl"])
        self.assertNotEqual(other[0].pk, AgentKnowledgeSource.objects.get(organization=self.org, default_key="tkbl").pk)
        with pytest.raises(UnknownDefaultError):
            add_defaults(self.org, ["nope"])

    def test_a_batch_with_an_unknown_default_adds_none_of_them(self):
        with pytest.raises(UnknownDefaultError):
            add_defaults(self.org, ["tkbl", "nope"])

        self.assertFalse(AgentKnowledgeSource.objects.filter(organization=self.org).exists())
        # so that trying again with the right keys adds, and so reads, them
        created, skipped = add_defaults(self.org, ["tkbl"])
        self.assertEqual(([source.default_key for source in created], skipped), (["tkbl"], []))

    def test_indexing_a_default_catalog(self):
        source = AgentKnowledgeSource.objects.create(organization=self.org, name="TKBL", kind=AgentKnowledgeSource.TKBL, default_key="tkbl")
        self.assertEqual(source_status(source), "pending")
        self.assertEqual(index_source(source, FakeLLM()), "indexed")
        source.refresh_from_db()
        self.assertEqual(source_status(source), "indexed")
        chunks = source.chunks.all()
        self.assertGreater(chunks.count(), 250)
        self.assertEqual(chunks.exclude(embedding_id="fake:hashed").count(), 0)
        self.assertTrue(all(chunk.title for chunk in chunks))

    def test_indexing_reads_uploads_and_replaces_what_it_read_before(self):
        source = add_source(self.org, "Manual", "Boilers need annual tune ups. " * 100)
        first = list(source.chunks.values_list("id", flat=True))
        self.assertTrue(first)
        index_source(source, FakeLLM(semantic=False))
        self.assertFalse(source.chunks.filter(id__in=first).exists())
        self.assertFalse(source.chunks.exclude(embedding_id="").exists())

    def test_unreadable_sources_are_flagged_not_raised(self):
        source = add_source(self.org, "Broken", "{not json", filename="broken.json", kind=AgentKnowledgeSource.TRM)
        self.assertEqual(source_status(source), "failed")
        self.assertIn("not valid JSON", source.index_error)
        self.assertFalse(source.chunks.exists())
        gone = AgentKnowledgeSource.objects.create(organization=self.org, name="Gone", default_key="no-longer-offered")
        self.assertEqual(index_source(gone, FakeLLM()), "failed")

    def test_an_embedding_outage_leaves_keyword_search(self):
        llm = FakeLLM()
        llm.embed = mock.Mock(side_effect=AgentLLMError("down"))
        source = add_source(self.org, "Manual", "Chillers use refrigerant. " * 40, llm=llm)
        self.assertEqual(source_status(source), "indexed")
        self.assertTrue(source.chunks.exists())
        self.assertFalse(source.chunks.exclude(embedding_id="").exists())

    def test_the_task_never_raises(self):
        source = AgentKnowledgeSource.objects.create(organization=self.org, name="Gone", default_key="no-longer-offered")
        self.assertEqual(index_knowledge_source(source.pk), "failed")
        self.assertIsNone(index_knowledge_source(0))
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertIsNone(index_knowledge_source(source.pk))
        with mock.patch("seed.agent.tasks.index_source", side_effect=RuntimeError("boom")):
            self.assertIsNone(index_knowledge_source(source.pk))

    def test_background_tasks_use_a_thread_only_when_celery_is_eager(self):
        task = mock.Mock()
        task.name = "seed.agent.tasks.example"
        with override_settings(CELERY_TASK_ALWAYS_EAGER=False, SEED_AGENT_THREAD_WHEN_EAGER=True):
            run_in_background(task, 1)
        task.delay.assert_called_once_with(1)

        task = mock.Mock()
        task.name = "seed.agent.tasks.example"
        with (
            override_settings(CELERY_TASK_ALWAYS_EAGER=True, SEED_AGENT_THREAD_WHEN_EAGER=True),
            mock.patch("seed.agent.tasks.threading.Thread") as thread,
        ):
            run_in_background(task, 2)
        thread.assert_called_once()
        thread.return_value.start.assert_called_once()
        task.delay.assert_not_called()

    def test_reference_retrieval_never_crosses_organizations(self):
        add_source(self.org, "Our manual", "The rooftop economizer saves cooling energy in mild climates.")
        add_source(self.other_org, "Their manual", "The secret economizer retrofit costs nine thousand dollars per unit.")

        for semantic in (True, False):
            mine, _ = retrieve_reference(self.org, FakeLLM(semantic=semantic), "economizer savings", ["economizer"])
            theirs, _ = retrieve_reference(self.other_org, FakeLLM(semantic=semantic), "economizer savings", ["economizer"])
            self.assertEqual({passage.title for passage in mine}, {"Our manual"})
            self.assertEqual({passage.title for passage in theirs}, {"Their manual"})
            self.assertNotIn("secret", " ".join(passage.text for passage in mine))
            self.assertNotIn("rooftop", " ".join(passage.text for passage in theirs))
            self.assertTrue(all(passage.kind == "reference" for passage in mine))

    def test_reference_retrieval_skips_unread_sources_and_waits_for_embeddings(self):
        unread = AgentKnowledgeSource.objects.create(organization=self.org, name="Unread", kind=AgentKnowledgeSource.TRM)
        AgentKnowledgeChunk.objects.create(source=unread, seq=0, text="The economizer is a secret.")
        self.assertEqual(retrieve_reference(self.org, FakeLLM(), "economizer", ["economizer"]), ([], []))

        source = add_source(self.org, "Manual", "Economizer dampers need functional testing every year.")
        source.chunks.update(embedding_id="", embedding=None)
        passages, notes = retrieve_reference(self.org, FakeLLM(), "economizer", ["economizer"])
        self.assertTrue(passages)
        self.assertIn("still being embedded", " ".join(notes))

    def test_catalog_entries_stand_alone_while_manual_pages_continue(self):
        catalog = AgentKnowledgeSource.objects.create(
            organization=self.org, name="TKBL", kind=AgentKnowledgeSource.TKBL, indexed_at="2026-01-01T00:00:00Z"
        )
        for seq, (title, text) in enumerate(
            (("EEM: boilers", "Replace boilers."), ("EEM: chillers", "Replace chillers."), ("EEM: lights", "Install LED lights."))
        ):
            AgentKnowledgeChunk.objects.create(source=catalog, seq=seq, title=title, text=text)
        passages, _ = retrieve_reference(self.org, FakeLLM(semantic=False), "chillers", ["chillers"])
        self.assertEqual([(passage.title, passage.text) for passage in passages], [("TKBL: EEM: chillers", "Replace chillers.")])

    def test_manuals_and_catalogs_are_both_searched(self):
        catalog = AgentKnowledgeSource.objects.create(
            organization=self.org, name="TKBL", kind=AgentKnowledgeSource.TKBL, indexed_at="2026-01-01T00:00:00Z"
        )
        AgentKnowledgeChunk.objects.create(source=catalog, seq=0, title="EEM: LED lighting", text="Replace lamps with LED lighting.")
        add_source(self.org, "NYS TRM", "LED lighting savings use deemed hours of use for lighting. " * 20)

        passages, _ = retrieve_reference(self.org, FakeLLM(semantic=False), "LED lighting", ["LED lighting"])

        self.assertEqual(sorted({passage.title.split(":")[0] for passage in passages}), ["NYS TRM", "TKBL"])

    def test_property_answers_use_the_organizations_library_only(self):
        add_source(self.org, "NYS TRM", "LED lighting retrofit deemed savings use 3,120 annual hours for offices.", filename="trm.md")
        add_source(self.other_org, "Foreign manual", "LED lighting confidential price list for Acme.", filename="foreign.md")
        view = FakePropertyViewFactory(organization=self.org).get_property_view()

        llm = FakeLLM(chat_replies=['{"question": "LED savings?", "queries": ["LED lighting"]}'])
        events = list(PropertyAgent(llm).ask(view, "What would LED lighting save?", []))

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual(
            [(source["kind"], source["title"]) for source in sources],
            [("property", "Property record"), ("reference", "NYS TRM: ".removesuffix(": "))],
        )
        self.assertIsNone(sources[1]["document_id"])
        prompt = json.dumps(llm.stream_calls)
        self.assertIn("Reference: NYS TRM", prompt)
        self.assertNotIn("Acme", prompt)
        self.assertNotIn("Foreign manual", prompt)

        # the owner can leave the library out of answers
        OrganizationAgent.objects.filter(organization=self.org).update(use_reference_library=False)
        llm = FakeLLM(chat_replies=['{"question": "LED savings?", "queries": ["LED lighting"]}'])
        events = list(PropertyAgent(llm).ask(view, "What would LED lighting save?", []))
        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual([source["kind"] for source in sources], ["property"])

    def test_sizes(self):
        add_source(self.org, "Manual", "word " * 1000)
        summary = config_summary(self.org)
        self.assertEqual(summary["knowledge"]["totals"]["sources"], 1)
        self.assertGreater(summary["knowledge"]["totals"]["contexts"], 3)
        self.assertEqual(summary["knowledge"]["sources"][0]["embedded_contexts"], summary["knowledge"]["totals"]["contexts"])
        self.assertEqual({default["key"]: default["added"] for default in summary["defaults"]}, {"tkbl": False, "nys-trm-v13": False})
        self.assertEqual(config_summary(self.other_org)["knowledge"]["totals"]["sources"], 0)

    def test_admin_usage_counts_only(self):
        add_source(self.org, "Manual", "secret " * 400)
        view = FakePropertyViewFactory(organization=self.org).get_property_view()
        document = InventoryDocument.objects.create(
            property=view.property, filename="a.idf", file_type=InventoryDocument.IDF, file=SimpleUploadedFile("a.idf", b"x")
        )
        from seed.agent.documents import index_document

        index_document(document, FakeLLM())

        usage = admin_usage()

        row = next(row for row in usage["organizations"] if row["id"] == self.org.id)
        other = next(row for row in usage["organizations"] if row["id"] == self.other_org.id)
        self.assertEqual((row["knowledge"]["sources"], row["documents"]["documents"]), (1, 1))
        self.assertEqual(row["contexts"], row["knowledge"]["contexts"] + row["documents"]["contexts"])
        self.assertEqual(row["tokens"], row["knowledge"]["tokens"] + row["documents"]["tokens"])
        self.assertGreater(row["tokens"], 400)
        self.assertEqual((other["contexts"], other["tokens"], other["agent_enabled"]), (0, 0, True))
        self.assertEqual(usage["totals"]["organizations"], len(usage["organizations"]))
        self.assertNotIn("secret", json.dumps(usage))

    def test_admin_usage_counts_building_files_as_documents_only_on_a_current_view(self):
        factory = FakePropertyViewFactory(organization=self.org)
        view = factory.get_property_view()
        for name, file_type in (("a.xml", BuildingFile.BUILDINGSYNC), ("b.xml", BuildingFile.HPXML)):
            BuildingFile.objects.create(
                file=SimpleUploadedFile(name, b"<x/>"), filename=name, file_type=file_type, property_state=view.state
            )
        # on a state no view shows
        orphan = FakePropertyStateFactory(organization=self.org).get_property_state()
        BuildingFile.objects.create(
            file=SimpleUploadedFile("c.xml", b"<x/>"), filename="c.xml", file_type=BuildingFile.BUILDINGSYNC, property_state=orphan
        )

        usage = admin_usage()

        row = next(row for row in usage["organizations"] if row["id"] == self.org.id)
        self.assertEqual(row["documents"]["documents"], 2)
        self.assertEqual(usage["totals"]["documents"], 2)
        self.assertEqual(row["documents"]["documents"], config_summary(self.org, self.org.root)["documents"]["documents"])


@override_settings(SEED_AGENT_ENABLED=True)
class AgentKnowledgeViewTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.other_owner = User.objects.create_user("other_owner@demo.com", password="test_pass")
        self.other_org, _, _ = create_organization(self.other_owner, "other-agent-org")
        self.login_as_root_owner()
        patcher = mock.patch("seed.agent.tasks.run_in_background")
        self.background = patcher.start()
        self.addCleanup(patcher.stop)

    def url(self, name, organization=None, **kwargs):
        suffix = "" if name == "usage" else f"?organization_id={(organization or self.org).id}"
        return reverse(f"api:v4:agent-knowledge-{name}", kwargs=kwargs) + suffix

    def put(self, data, organization=None):
        return self.client.put(self.url("config", organization), data=json.dumps(data), content_type="application/json")

    def post(self, name, data, organization=None, **kwargs):
        return self.client.post(self.url(name, organization, **kwargs), data=json.dumps(data), content_type="application/json")

    def upload(self, filename="manual.md", content=b"Boilers need annual tune ups.", organization=None, **fields):
        return self.client.post(self.url("upload", organization), data={"file": SimpleUploadedFile(filename, content), **fields})

    def test_config_lists_the_agent_its_library_and_the_defaults(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 100)
        add_source(self.other_org, "Not yours", "Other organization data.")

        response = self.client.get(self.url("config"))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["agent"], {**ALL_FEATURES_ON, "enabled": True, "admin_disabled": False, "use_reference_library": True})
        self.assertEqual([item["id"] for item in data["knowledge"]["sources"]], [source.id])
        self.assertEqual(data["knowledge"]["sources"][0]["kind"], "TRM")
        self.assertEqual(data["knowledge"]["sources"][0]["status"], "indexed")
        self.assertEqual(data["knowledge"]["totals"]["sources"], 1)
        self.assertEqual({default["key"] for default in data["defaults"]}, {"tkbl", "nys-trm-v13"})
        self.assertNotIn("Other organization", response.content.decode())

    def test_owners_change_the_switches(self):
        response = self.put({"use_reference_library": False})
        self.assertEqual(
            response.json()["agent"], {**ALL_FEATURES_ON, "enabled": True, "admin_disabled": False, "use_reference_library": False}
        )
        self.assertEqual(
            self.put({"enabled": False}).json()["agent"],
            {**ALL_FEATURES_ON, "enabled": False, "admin_disabled": False, "use_reference_library": False},
        )
        self.assertFalse(OrganizationAgent.objects.get(organization=self.org).enabled)
        self.assertFalse(OrganizationAgent.objects.get(organization=self.other_org).enabled is False)
        for body in ({"enabled": "yes"}, {"use_reference_library": 1}):
            self.assertEqual(self.put(body).status_code, 400)

    def test_switching_the_agent_off_turns_it_off_for_the_organization_only(self):
        view = FakePropertyViewFactory(organization=self.org).get_property_view()
        self.put({"enabled": False})
        status_url = reverse("api:v4:agent-agent-status") + f"?organization_id={self.org.id}"
        self.assertFalse(self.client.get(status_url).json()["enabled"])
        ask = reverse("api:v4:agent-ask-property", kwargs={"property_view_id": view.id}) + f"?organization_id={self.org.id}"
        self.assertEqual(self.client.post(ask, data=json.dumps({"question": "hi"}), content_type="application/json").status_code, 404)
        # the settings stay reachable, so it can be switched back on
        self.assertEqual(self.client.get(self.url("config")).status_code, 200)
        self.put({"enabled": True})
        self.assertTrue(self.client.get(status_url).json()["enabled"])

    def test_adding_defaults_queues_them_once(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post("add-defaults", {"keys": ["tkbl", "nys-trm-v13"]})
        data = response.json()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(sorted(item["default_key"] for item in data["queued"]), ["nys-trm-v13", "tkbl"])
        self.assertTrue(all(item["status"] == "pending" and item["origin"] == "default" for item in data["queued"]))
        self.assertEqual(self.background.call_count, 2)
        self.assertEqual({call.args[0] for call in self.background.call_args_list}, {index_knowledge_source})

        again = self.post("add-defaults", {"keys": ["tkbl"]}).json()
        self.assertEqual((again["queued"], again["skipped"]), ([], ["tkbl"]))
        self.assertEqual(self.post("add-defaults", {"keys": ["nope"]}).status_code, 400)
        for body in ({}, {"keys": []}, {"keys": "tkbl"}, {"keys": [1]}):
            self.assertEqual(self.post("add-defaults", body).status_code, 400)

    def test_uploads_are_read_in_the_background(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.upload("CA measures.json", b'[{"name": "LED"}]', kind="trm", name="CA TRM export")
        data = response.json()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            (data["name"], data["kind"], data["origin"], data["filename"], data["status"]),
            ("CA TRM export", "TRM", "upload", "CA measures.json", "pending"),
        )
        source = AgentKnowledgeSource.objects.get(pk=data["id"])
        self.assertEqual((source.organization_id, source.uploaded_by_id), (self.org.id, self.root_owner_user.id))
        self.background.assert_called_once_with(index_knowledge_source, source.pk)

    def test_etrm_is_not_a_separate_kind_of_manual(self):
        self.assertEqual([name for _, name in AgentKnowledgeSource.KINDS], ["TKBL", "TRM", "Other"])
        response = self.upload("CA.json", b'[{"name": "LED"}]', kind="etrm", name="CA export")
        self.assertEqual(response.status_code, 400)
        self.assertIn("trm, other", response.json()["message"])
        self.assertFalse(AgentKnowledgeSource.objects.filter(name="CA export").exists())

        self.assertEqual(self.upload("plain.txt").json()["kind"], "Other")
        self.assertEqual(self.upload("named.md").json()["name"], "named")

    def test_bad_uploads_are_refused(self):
        self.assertEqual(self.upload("tool.exe").status_code, 400)
        self.assertEqual(self.upload("noext").status_code, 400)
        self.assertEqual(self.upload(kind="book").status_code, 400)
        self.assertEqual(self.client.post(self.url("upload"), data={}).status_code, 400)
        with override_settings(SEED_AGENT_MAX_UPLOAD_MB=0):
            self.assertEqual(self.upload().status_code, 413)
        self.assertFalse(AgentKnowledgeSource.objects.filter(organization=self.org).exists())
        self.background.assert_not_called()

    def test_removing_a_source_removes_what_was_read_from_it(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 50)
        stored = Path(source.file.path)
        self.assertTrue(stored.exists())

        with self.captureOnCommitCallbacks(execute=True):  # the file goes once the deletion commits
            response = self.client.delete(self.url("remove-source", source_id=source.id))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(AgentKnowledgeSource.objects.filter(pk=source.pk).exists())
        self.assertFalse(AgentKnowledgeChunk.objects.filter(source_id=source.pk).exists())
        self.assertFalse(stored.exists())
        self.assertEqual(self.client.delete(self.url("remove-source", source_id=source.id)).status_code, 404)

    def test_reindexing_marks_the_source_pending_again(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 50)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post("reindex-source", {}, source_id=source.id)
        self.assertEqual((response.status_code, response.json()["status"]), (202, "pending"))
        self.background.assert_called_once_with(index_knowledge_source, source.pk)

    def test_reindexing_a_source_that_is_being_embedded_leaves_it_as_it_is(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 50)
        AgentKnowledgeSource.objects.filter(pk=source.pk).update(index_requested_at=timezone.now() - timedelta(minutes=1))
        source.refresh_from_db()

        with self.captureOnCommitCallbacks(execute=True):
            response = self.post("reindex-source", {}, source_id=source.id)

        self.assertEqual(response.status_code, 202)
        self.background.assert_not_called()
        read = AgentKnowledgeSource.objects.get(pk=source.pk)
        self.assertIsNotNone(read.indexed_at)
        self.assertEqual((read.indexed_at, read.index_requested_at), (source.indexed_at, source.index_requested_at))

    def test_another_organizations_sources_cannot_be_reached(self):
        theirs = add_source(self.other_org, "Theirs", "Other organization data.")
        # named in the URL with our organization, and with theirs (which we aren't a member of)
        for organization in (self.org, self.other_org):
            for response in (
                self.client.delete(self.url("remove-source", organization, source_id=theirs.id)),
                self.post("reindex-source", {}, organization, source_id=theirs.id),
                self.client.get(self.url("config", organization)),
            ):
                if response.status_code == 200:
                    self.assertEqual(response.json()["knowledge"]["sources"], [])
                else:
                    self.assertIn(response.status_code, (403, 404))
        self.assertTrue(AgentKnowledgeSource.objects.filter(pk=theirs.pk).exists())
        self.assertEqual(self.upload(organization=self.other_org).status_code, 403)
        self.assertEqual(self.post("add-defaults", {"keys": ["tkbl"]}, self.other_org).status_code, 403)
        self.assertEqual(self.put({"enabled": False}, self.other_org).status_code, 403)
        self.assertTrue(OrganizationAgent.objects.get(organization=self.other_org).enabled)
        self.background.assert_not_called()

    def test_only_owners_change_anything(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 50)
        viewer = User.objects.create_user("viewer@demo.com", password="test_pass")
        self.org.add_member(viewer, self.org.root.id, ROLE_VIEWER)
        for username in (self.root_member_user_details["username"], "viewer@demo.com"):
            password = "test_pass"
            self.client.login(username=username, password=password)
            with self.subTest(user=username):
                self.assertEqual(self.client.get(self.url("config")).status_code, 200)
                self.assertEqual(self.put({"enabled": False}).status_code, 403)
                self.assertEqual(self.post("add-defaults", {"keys": ["tkbl"]}).status_code, 403)
                self.assertEqual(self.upload().status_code, 403)
                self.assertEqual(self.client.delete(self.url("remove-source", source_id=source.id)).status_code, 403)
                self.assertEqual(self.post("reindex-source", {}, source_id=source.id).status_code, 403)
        self.assertTrue(AgentKnowledgeSource.objects.filter(pk=source.pk).exists())
        self.assertTrue(OrganizationAgent.objects.get(organization=self.org).enabled)

    def test_everything_is_not_found_when_the_server_has_agents_off(self):
        source = add_source(self.org, "Manual", "Boilers need tune ups. " * 50)
        with override_settings(SEED_AGENT_ENABLED=False):
            for response in (
                self.client.get(self.url("config")),
                self.put({"enabled": False}),
                self.post("add-defaults", {"keys": ["tkbl"]}),
                self.upload(),
                self.client.delete(self.url("remove-source", source_id=source.id)),
                self.post("reindex-source", {}, source_id=source.id),
            ):
                self.assertEqual(response.status_code, 404)

    def test_the_admin_page_is_for_superusers(self):
        add_source(self.org, "Manual", "Boilers need tune ups. " * 50)

        self.assertEqual(self.client.get(self.url("usage")).status_code, 403)  # an owner
        self.login_as_root_member()
        self.assertEqual(self.client.get(self.url("usage")).status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get(self.url("usage")).status_code, (401, 403))

        self.client.login(**self.superuser_details)
        response = self.client.get(self.url("usage"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        ours = next(row for row in data["organizations"] if row["id"] == self.org.id)
        self.assertEqual(ours["knowledge"]["sources"], 1)
        self.assertGreater(ours["tokens"], 50)
        self.assertEqual({row["id"] for row in data["organizations"]}, {self.org.id, self.other_org.id})
        self.assertNotIn("Boilers", response.content.decode())
