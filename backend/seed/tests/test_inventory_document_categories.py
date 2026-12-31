"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The documents uploaded for a property: the four kinds (a building energy model, a feasibility report, an audit report, and
other) with the files each takes, and an upload that has saved the document never says that it did not
"""

import json
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import reverse
from quantityfield.units import ureg

from seed.agent.documents import index_document
from seed.models import InventoryDocument
from seed.serializers.properties import PropertyViewAsStateSerializer
from seed.tests.test_agent import FakeLLM
from seed.tests.test_agent_admin import AgentAdminTestCase
from seed.tests.test_agent_feasibility import PDF, REPORT

XML = b'<?xml version="1.0"?><Audit><Facility><Sites><Site><Name>Tower</Name></Site></Sites></Facility></Audit>'
# A file of each extension that is what its extension says
CONTENT = {
    "idf": b"Version,\n  9.4;",
    "osm": b"OS:Version,\n  {0b1d};",
    "docx": REPORT,
    "pdf": PDF,
    "xml": XML,
    "txt": b"Notes on the building",
    "md": b"# Notes on the building",
    "dxf": b"0\nSECTION",
}
# The four kinds of document and the extensions of each: keep them
CATEGORIES = {
    "Building energy model": ("idf", "osm"),
    "Feasibility Report": ("docx", "pdf"),
    "Audit Report": ("xml", "pdf", "docx"),
    "Other": ("txt", "md", "docx", "pdf"),
}


@override_settings(SEED_AGENT_ENABLED=True)
class DocumentCategoryTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_root_owner()
        self.documents = InventoryDocument.objects.filter(property=self.root_view.property)

    def upload(self, extension, **fields):
        url = reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"upload_inventory_document/?organization_id={self.org.pk}"
        return self.client.put(
            url,
            data=encode_multipart(data={"file": SimpleUploadedFile(f"file.{extension}", CONTENT[extension]), **fields}, boundary=BOUNDARY),
            content_type=MULTIPART_CONTENT,
        )

    def test_each_kind_of_document_takes_its_extensions_and_no_others(self):
        for category, accepted in CATEGORIES.items():
            for extension in InventoryDocument.ALLOWED_EXTENSIONS:
                with self.subTest(category=category, extension=extension):
                    before = self.documents.count()
                    response = self.upload(extension, category=category)

                    if extension in accepted:
                        self.assertEqual(response.status_code, 200, response.content)
                        saved = self.documents.latest("created")
                        self.assertEqual(
                            (saved.category, saved.file_type, saved.filename),
                            (
                                InventoryDocument.str_to_category(category),
                                InventoryDocument.file_type_of(f"x.{extension}"),
                                f"file.{extension}",
                            ),
                        )
                    else:
                        self.assertEqual(response.status_code, 400)
                        self.assertFalse(response.json()["success"])
                        self.assertEqual(self.documents.count(), before)

    def test_a_file_that_a_kind_of_document_does_not_take_says_which_it_takes(self):
        messages = {
            ("Building energy model", "pdf"): "Building energy model files must be .idf or .osm files.",
            ("Feasibility Report", "xml"): "Feasibility Report files must be .docx or .pdf files.",
            ("Audit Report", "txt"): "Audit Report files must be .xml, .pdf or .docx files.",
            ("Other", "xml"): "Other files must be .txt, .md, .docx or .pdf files.",
            ("Other", "dxf"): "Other files must be .txt, .md, .docx or .pdf files.",
        }
        for (category, extension), message in messages.items():
            self.assertEqual(self.upload(extension, category=category).json()["message"], message)

    def test_a_kind_of_document_may_be_named_by_its_number_or_in_any_case(self):
        for category in ("building energy model", "BUILDING_ENERGY_MODEL", "2", 2):
            self.assertEqual(self.upload("osm", category=category).status_code, 200, category)
        self.assertEqual(self.upload("osm", category="Model").status_code, 400)

    def test_a_document_uploaded_without_a_kind_gets_one_from_its_file_as_the_legacy_ui_uploads_it(self):
        expected = {
            "idf": InventoryDocument.BUILDING_ENERGY_MODEL,
            "osm": InventoryDocument.BUILDING_ENERGY_MODEL,
            "xml": InventoryDocument.AUDIT_REPORT,
            "pdf": InventoryDocument.OTHER,
            "docx": InventoryDocument.OTHER,
            "txt": InventoryDocument.OTHER,
            "md": InventoryDocument.OTHER,
            "dxf": InventoryDocument.OTHER,
        }
        for extension, category in expected.items():
            self.assertEqual(self.upload(extension).status_code, 200, extension)
            self.assertEqual(self.documents.get(filename=f"file.{extension}").category, category, extension)
        # a legacy upload names only the type, and a DXF file is still a DXF file
        self.assertEqual(self.upload("dxf", file_type="DXF").status_code, 200)
        self.assertEqual(self.documents.filter(file_type=InventoryDocument.DXF).count(), 2)

    def test_an_xml_file_is_checked_by_its_content(self):
        url = reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"upload_inventory_document/?organization_id={self.org.pk}"
        response = self.client.put(
            url,
            data=encode_multipart(
                data={"file": SimpleUploadedFile("audit.xml", b"MZ\x90\x00"), "category": "Audit Report"}, boundary=BOUNDARY
            ),
            content_type=MULTIPART_CONTENT,
        )
        self.assertEqual((response.status_code, response.json()["message"]), (400, "The file is not a valid .xml file."))
        self.assertFalse(self.documents.exists())

    def test_the_property_lists_each_document_with_its_type_and_kind(self):
        for extension, category in (("xml", "Audit Report"), ("txt", "Other"), ("md", "Other"), ("idf", "Building energy model")):
            self.upload(extension, category=category)

        detail = self.client.get(reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"?organization_id={self.org.pk}").json()

        listed = {item["filename"]: (item["file_type"], item["category"]) for item in detail["property"]["inventory_documents"]}
        self.assertEqual(
            listed,
            {
                "file.xml": ("XML", "Audit Report"),
                "file.txt": ("TXT", "Other"),
                "file.md": ("MD", "Other"),
                "file.idf": ("IDF", "Building energy model"),
            },
        )

    def test_the_list_says_where_to_get_each_document_and_only_those_who_may_see_it_can_get_it(self):
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        # the protected media endpoint, whatever the settings module (Docker settings serve /media/ through nginx)
        self.enterContext(override_settings(MEDIA_ROOT=media_root, MEDIA_URL="/api/v3/media/"))
        self.upload("pdf", category="Audit Report")
        self.upload("xml", category="Audit Report")
        url = reverse("api:v4:agent-documents", kwargs={"property_view_id": self.root_view.id}) + f"?organization_id={self.org.id}"

        listed = {item["filename"]: item["file"] for item in self.client.get(url).json()["documents"]}

        self.assertEqual(set(listed), {"file.pdf", "file.xml"})
        for name, content in (("file.pdf", PDF), ("file.xml", XML)):
            served = self.client.get(listed[name])
            self.assertEqual((served.status_code, served.content), (200, content), name)
            # a file is never shown by the page that serves it, only downloaded
            self.assertTrue(served["Content-Disposition"].startswith("attachment"), name)
        self.client.logout()
        self.client.login(username="admin-other@demo.com", password="test_pass")
        self.assertEqual(self.client.get(listed["file.pdf"]).status_code, 404)

    def test_the_agent_reads_text_markdown_and_xml_documents(self):
        for extension, category in (("txt", "Other"), ("md", "Other"), ("xml", "Audit Report")):
            self.assertEqual(self.upload(extension, category=category).status_code, 200)

        for document in self.documents:
            with self.subTest(document.filename):
                self.assertEqual(index_document(document, FakeLLM()), "indexed")
        notes = self.documents.get(filename="file.md").chunks.get()
        self.assertEqual(notes.text, "# Notes on the building")
        audit = self.documents.get(filename="file.xml").chunks.get()
        self.assertIn("Facility > Sites > Site > Name: Tower", audit.text)
        self.assertEqual(self.documents.get(filename="file.xml").label(), "Audit Report: file.xml")


@override_settings(SEED_AGENT_ENABLED=True)
class UploadResponseTests(AgentAdminTestCase):
    """A document that is saved is never reported as not saved, whatever is wrong with describing its property"""

    def setUp(self):
        super().setUp()
        self.login_as_root_owner()
        self.url = (
            reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"upload_inventory_document/?organization_id={self.org.pk}"
        )

    def upload(self):
        return self.client.put(
            self.url,
            data=encode_multipart(data={"file": SimpleUploadedFile("audit.pdf", PDF), "category": "Audit Report"}, boundary=BOUNDARY),
            content_type=MULTIPART_CONTENT,
        )

    def saved(self):
        return InventoryDocument.objects.filter(property=self.root_view.property, filename="audit.pdf").count()

    def test_the_property_of_a_document_with_water_use_is_described(self):
        state = self.root_view.state
        state.water_use = ureg.Quantity(12.5, "kgal/year")
        state.wui = ureg.Quantity(3.0, "gal/ft**2/year")
        state.save()

        response = self.upload()

        self.assertEqual(response.status_code, 200, response.content)
        described = response.json()["data"]["property_view"]["state"]
        self.assertIsInstance(described["water_use"], float)
        self.assertIsInstance(described["wui"], float)
        self.assertEqual(self.saved(), 1)

    def test_the_state_of_a_property_view_is_serialized_with_its_water_use_in_the_units_it_is_shown_in(self):
        state = self.root_view.state
        state.indoor_water_use = ureg.Quantity(2.0, "kgal/year")
        state.save()

        data = PropertyViewAsStateSerializer(self.root_view).data["state"]

        self.assertEqual(data["indoor_water_use"], 2.0)
        self.assertIsNone(data["outdoor_water_use"])

    def test_a_property_that_cannot_be_described_does_not_make_a_saved_document_fail(self):
        with (
            mock.patch("seed.views.v3.properties.PropertyViewAsStateSerializer", side_effect=Exception("cannot describe")),
            self.assertLogs("seed.views.v3.properties", level="ERROR"),
        ):
            response = self.upload()

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["success"], body["data"]["property_view"]), (True, None))
        self.assertEqual(self.saved(), 1)

    def test_a_document_that_cannot_be_saved_says_so(self):
        with (
            mock.patch.object(InventoryDocument.objects, "create", side_effect=Exception("secret detail")),
            self.assertLogs("seed.views.v3.properties", level="ERROR"),
        ):
            response = self.upload()

        self.assertEqual((response.status_code, response.json()), (500, {"success": False, "message": "Could not save the document"}))
        self.assertEqual(self.saved(), 0)
        self.assertNotIn("secret detail", json.dumps(response.json()))
