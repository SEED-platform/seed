"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The SEED Agent reads BuildingSync (and HPXML) files like uploaded documents, and finds them from the property and inventory agents
"""

import io
import json
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.advisor import Advisor
from seed.agent.documents import STATUS_INDEXED, STATUS_UNSUPPORTED, UnreadableDocumentError, index_building_file, xml_pieces
from seed.agent.property_agent import PropertyAgent
from seed.agent.search import evidence, mentioning
from seed.agent.tasks import index_agent_building_file
from seed.models import BuildingFile, OrganizationAgent, PropertyState, PropertyView
from seed.test_helpers.fake import FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.tests.test_agent_admin import AgentAdminTestCase

DATA = Path(__file__).resolve().parent.parent / "building_sync" / "tests" / "data"
MEASURES = "buildingsync_ex01_measures.xml"
LED = "light emitting diode"


class XmlReadingTests(SimpleTestCase):
    def pieces(self, name):
        with (DATA / name).open("rb") as handle:
            return xml_pieces(handle)

    def test_a_buildingsync_file_is_read_as_paths_and_values_by_part(self):
        pieces = self.pieces(MEASURES)
        self.assertEqual({piece.title for piece in pieces}, {"Sites", "Measures", "Reports"})
        measures = " ".join(piece.text for piece in pieces if piece.title == "Measures")
        self.assertIn("LightingImprovements > MeasureName: Retrofit with light emitting diode technologies", measures)

    def test_entities_are_never_resolved(self):
        text = " ".join(piece.text for piece in self.pieces("xxe.xml"))
        # the entity is left out, never replaced with the file it names
        self.assertRegex(text, r"StreetAddress: XXE-(;|$)")

    def test_a_broken_file_is_reported(self):
        with self.assertRaisesMessage(UnreadableDocumentError, "The XML could not be read"):
            xml_pieces(io.BytesIO(b"<auc:BuildingSync><unclosed>"))


@override_settings(SEED_AGENT_ENABLED=True)
class BuildingFileTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.other_view = self.add_view("Other Tower", self.org.root)

    def attach(self, view, name=MEASURES, file_type=BuildingFile.BUILDINGSYNC, **fields):
        building_file = BuildingFile.objects.create(
            file=SimpleUploadedFile(name, (DATA / name).read_bytes()), filename=name, file_type=file_type, property_state=view.state
        )
        BuildingFile.objects.filter(pk=building_file.pk).update(**fields)
        building_file.refresh_from_db()
        return building_file

    def read(self, view, name=MEASURES):
        building_file = self.attach(view, name)
        self.assertEqual(index_building_file(building_file, FakeLLM()), STATUS_INDEXED)
        return building_file

    def property_url(self, name, **kwargs):
        return reverse(f"api:v4:agent-{name}", kwargs=kwargs) + f"?organization_id={self.org.id}"

    # Reading

    def test_an_imported_file_is_queued_once_it_is_on_the_view_and_its_merged_copy_only(self):
        building_file = BuildingFile.objects.create(
            file=SimpleUploadedFile(MEASURES, (DATA / MEASURES).read_bytes()), filename=MEASURES, file_type=BuildingFile.BUILDINGSYNC
        )
        with self.captureOnCommitCallbacks(execute=True):
            success, state, view, _ = building_file.process(self.org.id, self.cycle, property_view=self.root_view)
        self.assertTrue(success)
        copy = state.building_files.get()
        self.assertEqual(view.state, state)
        self.assertNotEqual(copy.pk, building_file.pk)
        self.assertEqual(self.queued(), {(index_agent_building_file, copy.pk)})

    def test_a_merged_copy_is_queued_for_reading_too(self):
        original = self.attach(self.root_view)
        merged = self.add_view("Merged Tower", self.org.root)

        with self.captureOnCommitCallbacks(execute=True):
            PropertyState.merge_relationships(merged.state, self.other_view.state, self.root_view.state)

        copy = merged.state.building_files.get()
        self.assertNotEqual(copy.pk, original.pk)
        self.assertEqual(self.queued(), {(index_agent_building_file, copy.pk)})

    def test_nothing_is_queued_when_the_agent_is_off(self):
        OrganizationAgent.objects.update_or_create(organization=self.org, defaults={"enabled": False})
        building_file = BuildingFile.objects.create(
            file=SimpleUploadedFile(MEASURES, (DATA / MEASURES).read_bytes()), filename=MEASURES, file_type=BuildingFile.BUILDINGSYNC
        )
        with self.captureOnCommitCallbacks(execute=True):
            building_file.process(self.org.id, self.cycle, property_view=self.root_view)
        self.assertEqual(self.queued(), set())

    def test_a_file_is_read_into_passages(self):
        building_file = self.read(self.root_view)
        building_file.refresh_from_db()
        self.assertIsNotNone(building_file.indexed_at)
        titles = set(building_file.chunks.values_list("title", flat=True))
        self.assertEqual(titles, {"Sites", "Measures", "Reports"})
        self.assertTrue(building_file.chunks.filter(text__icontains=LED).exists())
        self.assertFalse(building_file.chunks.filter(embedding_id="").exists())

    def test_a_copy_of_a_read_file_reuses_its_passages(self):
        original = self.read(self.root_view)
        copy = BuildingFile.objects.create(
            file=original.file.name, filename=MEASURES, file_type=BuildingFile.BUILDINGSYNC, property_state=self.other_view.state
        )
        with mock.patch("seed.agent.documents.read_building_file") as read:
            self.assertEqual(index_building_file(copy, FakeLLM()), STATUS_INDEXED)
        read.assert_not_called()
        texts = list(original.chunks.order_by("seq").values_list("text", flat=True))
        self.assertEqual(list(copy.chunks.order_by("seq").values_list("text", flat=True)), texts)

    def test_a_file_on_no_state_is_not_read(self):
        building_file = self.attach(self.root_view)
        building_file.property_state = None
        self.assertEqual(index_building_file(building_file, FakeLLM()), STATUS_UNSUPPORTED)

    # Property questions and the advisor

    def test_a_property_question_is_answered_from_the_buildingsync_file(self):
        self.read(self.root_view)
        llm = FakeLLM(chat_replies=[json.dumps({"question": "Which lighting measures were proposed?", "queries": [LED]})])

        events = list(PropertyAgent(llm).ask(self.root_view, "Which lighting measures were proposed?", []))

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        files = [source for source in sources if source["kind"] == "building_file"]
        self.assertTrue(files)
        self.assertTrue(files[0]["title"].startswith(f"BuildingSync file {MEASURES}"))
        self.assertIsNone(files[0]["document_id"])
        self.assertIn(LED, llm.stream_calls[0][-1]["content"])
        self.assertFalse(any("No documents" in event.get("text", "") for event in events))

    def test_another_views_file_is_never_a_source(self):
        self.read(self.other_view)
        llm = FakeLLM(chat_replies=[json.dumps({"question": "Which lighting measures?", "queries": [LED]})])

        events = list(PropertyAgent(llm).ask(self.root_view, "Which lighting measures?", []))

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertNotIn("building_file", [source["kind"] for source in sources])
        self.assertNotIn(LED, json.dumps(llm.stream_calls))

    def test_the_advisor_reads_the_buildingsync_file(self):
        self.read(self.root_view)

        events = list(Advisor(FakeLLM(tokens=("1. **Retrofit lighting** ", "[1]."))).advise(self.root_view))

        sources = next(event for event in events if event["type"] == "sources")["sources"]
        self.assertIn("building_file", [source["kind"] for source in sources])
        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertNotIn("Documents such as an energy audit", advisor["missing"])

    # Inventory search

    def test_the_inventory_search_finds_a_building_by_its_buildingsync_file(self):
        self.read(self.root_view)
        views = PropertyView.objects.filter(pk__in=[self.root_view.pk, self.other_view.pk])

        self.assertEqual(mentioning(views, [LED]), {self.root_view.property_id})
        found = evidence(views.filter(pk=self.root_view.pk), [LED])[self.root_view.property_id]
        self.assertEqual(found[0].kind, "document")
        self.assertTrue(found[0].text.startswith(f"BuildingSync {MEASURES}: "))

    def test_the_inventory_search_never_finds_a_file_outside_the_views_it_is_given(self):
        self.read(self.root_view)
        other_org_view = self.other_org_view()
        self.read(other_org_view)

        views = PropertyView.objects.filter(pk=self.other_view.pk)
        self.assertEqual(mentioning(views, [LED]), set())
        self.assertEqual(evidence(views, [LED]), {})

    def other_org_view(self):
        return FakePropertyViewFactory(organization=self.other_org).get_property_view()

    # Endpoints and the command

    # the protected media endpoint, whatever the settings module (Docker settings serve /media/ through nginx)
    @override_settings(MEDIA_URL="/api/v3/media/")
    def test_the_property_documents_list_the_buildingsync_files(self):
        self.read(self.root_view)
        self.login_as_root_owner()

        documents = self.client.get(self.property_url("documents", property_view_id=self.root_view.id)).json()["documents"]

        self.assertEqual(len(documents), 1)
        self.assertEqual(
            {key: documents[0][key] for key in ("filename", "file_type", "status", "source")},
            {"filename": MEASURES, "file_type": "BuildingSync", "status": "indexed", "source": "building_file"},
        )
        self.assertGreater(documents[0]["chunk_count"], 0)
        # where to get the file, which the media endpoint serves to those who may see it
        self.assertRegex(documents[0]["file"], r"^/api/v3/media/buildingsync_files/")

    def test_reading_a_propertys_documents_again_includes_its_files(self):
        building_file = self.read(self.root_view)
        self.login_as_root_owner()

        response = self.client.post(
            self.property_url("reindex", property_view_id=self.root_view.id), data="{}", content_type="application/json"
        )

        self.assertEqual(response.status_code, 202)
        self.assertIn((index_agent_building_file, building_file.pk), self.queued())

    def test_an_owner_reads_one_file_again_by_its_source(self):
        failed = self.attach(self.root_view, index_error="The XML could not be read.")
        other_org_file = self.attach(self.other_org_view())
        self.login_as_root_owner()

        response = self.post("reindex-document", {"source": "building_file"}, document_id=failed.pk)
        self.assertEqual((response.status_code, response.json()), (202, {"queued": 1}))
        self.assertIn((index_agent_building_file, failed.pk), self.queued())
        # a document id is not a building file id
        self.assertEqual(self.post("reindex-document", document_id=failed.pk).status_code, 404)
        self.assertEqual(self.post("reindex-document", {"source": "building_file"}, document_id=other_org_file.pk).status_code, 404)

    def test_an_owner_reads_the_unread_files_and_sees_the_failed_ones(self):
        unread = self.attach(self.root_view)
        failed = self.attach(self.child_view, index_error="The XML could not be read.")
        self.attach(self.other_view, indexed_at=timezone.now())
        self.login_as_root_owner()

        reading = self.client.get(self.url("config")).json()["reading"]
        self.assertEqual(reading["counts"]["indexed"], 1)
        self.assertEqual(
            [(item["id"], item["source"], item["property_view_id"]) for item in reading["failed"]],
            [(failed.pk, "building_file", self.child_view.pk)],
        )

        response = self.post("reindex-documents")
        self.assertEqual((response.status_code, response.json()), (202, {"queued": 2}))
        self.assertEqual(self.queued(), {(index_agent_building_file, unread.pk), (index_agent_building_file, failed.pk)})

    def test_the_command_reads_the_files_too(self):
        unread = self.attach(self.root_view)
        call_command("agent_index", "--org", str(self.org.pk), "--documents", stdout=io.StringIO())
        self.assertIn((index_agent_building_file, unread.pk), self.queued())
