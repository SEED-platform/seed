"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Feasibility reports (PDF or Word) uploaded for a property, and the content checks of uploads
"""

import io
import json
import zipfile
from pathlib import Path
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import reverse

from seed.agent.advisor import Advisor
from seed.agent.documents import UnreadableDocumentError, index_document, read_docx
from seed.agent.knowledge import read_file_pieces
from seed.agent.property_agent import PropertyAgent
from seed.models import InventoryDocument
from seed.tests.test_agent import FakeLLM
from seed.tests.test_agent_admin import AgentAdminTestCase
from seed.utils.upload_checks import upload_problem

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PDF = (Path(__file__).parent / "data" / "test-document.pdf").read_bytes()


def docx(*blocks: str, prolog: str = "") -> bytes:
    """A minimal Word document whose body holds the given XML blocks (w:p and w:tbl elements)"""
    body = f'{prolog}<w:document xmlns:w="{W}"><w:body>{"".join(blocks)}</w:body></w:document>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", body)
    return buffer.getvalue()


def paragraph(text: str, *, new_page: bool = False) -> str:
    mark = "<w:r><w:lastRenderedPageBreak/></w:r>" if new_page else ""
    return f"<w:p>{mark}<w:r><w:t>{text}</w:t></w:r></w:p>"


def paragraph_across_pages(before: str, after: str, mark: str = "<w:lastRenderedPageBreak/>") -> str:
    """A paragraph whose page break (Word's mark or a hard break) comes between two runs of its text"""
    return f"<w:p><w:r><w:t>{before}</w:t></w:r><w:r>{mark}</w:r><w:r><w:t>{after}</w:t></w:r></w:p>"


def table(*rows: tuple[str, ...]) -> str:
    cells = "".join("<w:tr>" + "".join(f"<w:tc>{paragraph(cell)}</w:tc>" for cell in row) + "</w:tr>" for row in rows)
    return f"<w:tbl>{cells}</w:tbl>"


REPORT = docx(
    paragraph("Feasibility study for 100 Main St"),
    paragraph("Measure 1 replaces the chiller with a magnetic bearing chiller."),
    table(("Measure", "Cost", "Payback"), ("Magnetic bearing chiller", "$420,000", "7.5 years")),
    paragraph("Measure 2 adds rooftop solar.", new_page=True),
)


class WordDocumentTests(SimpleTestCase):
    def test_paragraphs_and_table_rows_are_read_by_page(self):
        pages = read_docx(io.BytesIO(REPORT))
        self.assertEqual([number for _, number in pages], [1, 2])
        self.assertIn("Measure 1 replaces the chiller", pages[0][0])
        self.assertIn("Magnetic bearing chiller | $420,000 | 7.5 years", pages[0][0])
        self.assertEqual(pages[1][0], "Measure 2 adds rooftop solar.")

    def test_a_document_without_page_marks_is_one_unnumbered_page(self):
        self.assertEqual(read_docx(io.BytesIO(docx(paragraph("One"), paragraph("Two")))), [("One\nTwo", None)])

    def test_a_paragraph_is_split_where_the_page_breaks_in_it(self):
        for mark in ("<w:lastRenderedPageBreak/>", '<w:br w:type="page"/>'):
            with self.subTest(mark=mark):
                pages = read_docx(io.BytesIO(docx(paragraph("Intro"), paragraph_across_pages("Ends page one.", "Begins page two.", mark))))
                self.assertEqual(pages, [("Intro\nEnds page one.", 1), ("Begins page two.", 2)])

    def test_a_hard_break_that_word_also_marked_is_one_page_break(self):
        both = '<w:br w:type="page"/></w:r><w:r><w:lastRenderedPageBreak/>'
        pages = read_docx(io.BytesIO(docx(paragraph_across_pages("One", "Two", both))))

        self.assertEqual(pages, [("One", 1), ("Two", 2)])

    def test_a_table_row_that_begins_a_page_is_on_it(self):
        rows = "".join(f"<w:tr><w:tc>{paragraph(text, new_page=new)}</w:tc></w:tr>" for text, new in (("First", False), ("Second", True)))

        self.assertEqual(read_docx(io.BytesIO(docx(f"<w:tbl>{rows}</w:tbl>"))), [("First", 1), ("Second", 2)])

    def test_a_table_row_is_split_where_the_page_breaks_in_it(self):
        row = (
            f"<w:tr><w:tc>{paragraph('Chiller')}</w:tc><w:tc>{paragraph_across_pages('Magnetic bearing,', 'continued')}</w:tc>"
            f"<w:tc>{paragraph('$420,000')}</w:tc></w:tr>"
        )

        pages = read_docx(io.BytesIO(docx(paragraph("Intro"), f"<w:tbl>{row}</w:tbl>")))

        self.assertEqual(pages, [("Intro\nChiller | Magnetic bearing,", 1), ("continued | $420,000", 2)])

    def test_what_is_not_a_word_document_is_refused(self):
        with pytest.raises(UnreadableDocumentError, match="not a Word"):
            read_docx(io.BytesIO(b"%PDF-1.7 not a zip"))
        with pytest.raises(UnreadableDocumentError, match="not a Word"):
            read_docx(io.BytesIO(docx(paragraph("x"))[:30]))

    def test_a_body_that_unpacks_too_large_is_refused(self):
        with (
            mock.patch("seed.agent.documents.MAX_DOCX_XML_BYTES", 100),
            pytest.raises(UnreadableDocumentError, match="too large"),
        ):
            read_docx(io.BytesIO(docx(*(paragraph("words") for _ in range(20)))))

    def test_entities_are_never_resolved(self):
        prolog = '<?xml version="1.0"?><!DOCTYPE w:document [<!ENTITY xxe SYSTEM "file:///etc/hostname">]>'
        pages = read_docx(io.BytesIO(docx(paragraph("Host-&xxe;"), prolog=prolog)))
        self.assertEqual(pages, [("Host-", None)])

    def test_a_reference_library_reads_word_documents_too(self):
        pieces = read_file_pieces("manual.docx", io.BytesIO(REPORT))
        self.assertEqual([piece.page for piece in pieces], [1, 2])


class UploadCheckTests(SimpleTestCase):
    def problem(self, name, content):
        return upload_problem(SimpleUploadedFile(name, content), name.rsplit(".", 1)[-1])

    def test_files_are_what_their_extension_says(self):
        self.assertEqual(self.problem("audit.pdf", PDF), "")
        self.assertEqual(self.problem("study.docx", REPORT), "")
        self.assertEqual(self.problem("notes.md", "Chillers à 7 °C".encode()), "")
        self.assertEqual(self.problem("model.idf", b"\xff\xfe binary is not checked for drawings and models"), "")

    def test_a_renamed_file_is_refused(self):
        self.assertEqual(self.problem("audit.pdf", b"MZ\x90\x00 an executable"), "The file is not a valid .pdf file.")
        self.assertEqual(self.problem("study.docx", PDF), "The file is not a valid .docx file.")
        self.assertEqual(self.problem("notes.txt", b"\xff\xfe\x00\x01"), "The file is not a text (UTF-8) .txt file.")

    def test_a_long_text_file_cut_inside_a_character_is_still_text(self):
        content = b"a" + "é".encode() * 40_000  # the 64 KB cut falls in the middle of a two-byte character
        self.assertEqual(self.problem("notes.txt", content), "")

    def test_names_of_types_and_categories(self):
        self.assertEqual(InventoryDocument.file_type_of("Study.DOCX"), InventoryDocument.DOCX)
        self.assertEqual(InventoryDocument.file_type_of("README"), InventoryDocument.UNKNOWN)
        for name in ("Feasibility Report", "feasibility report", "feasibility_report", "1", 1):
            self.assertEqual(InventoryDocument.str_to_category(name), InventoryDocument.FEASIBILITY_REPORT, name)
        self.assertEqual(InventoryDocument.str_to_category("building energy model"), InventoryDocument.BUILDING_ENERGY_MODEL)
        self.assertEqual(InventoryDocument.str_to_category("Audit Report"), InventoryDocument.AUDIT_REPORT)
        self.assertEqual(InventoryDocument.str_to_category(None), InventoryDocument.OTHER)
        self.assertIsNone(InventoryDocument.str_to_category("Invoice"))

    def test_the_categories_and_the_extensions_of_each_are_the_four_the_upload_dialog_offers(self):
        # These are what people asked for: keep every one, with its extensions
        self.assertEqual(
            [(name, InventoryDocument.CATEGORY_EXTENSIONS[value]) for value, name in InventoryDocument.CATEGORIES],
            [
                ("Building energy model", ("idf", "osm")),
                ("Feasibility Report", ("docx", "pdf")),
                ("Audit Report", ("xml", "pdf", "docx")),
                ("Other", ("txt", "md", "docx", "pdf")),
            ],
        )
        # and no type that documents were saved with is gone
        self.assertEqual(
            [name for _, name in InventoryDocument.FILE_TYPES], ["Unknown", "PDF", "OSM", "IDF", "DXF", "DOCX", "XML", "TXT", "MD"]
        )
        for extensions in InventoryDocument.CATEGORY_EXTENSIONS.values():
            self.assertTrue(set(extensions) <= set(InventoryDocument.ALLOWED_EXTENSIONS))

    def test_a_document_uploaded_without_a_category_gets_one_from_its_extension(self):
        for extension, category in (
            ("idf", InventoryDocument.BUILDING_ENERGY_MODEL),
            ("osm", InventoryDocument.BUILDING_ENERGY_MODEL),
            ("xml", InventoryDocument.AUDIT_REPORT),
            ("pdf", InventoryDocument.OTHER),
            ("docx", InventoryDocument.OTHER),
            ("txt", InventoryDocument.OTHER),
            ("md", InventoryDocument.OTHER),
            ("dxf", InventoryDocument.OTHER),
        ):
            self.assertEqual(InventoryDocument.category_of(extension), category, extension)

    def test_a_label_says_what_the_document_is_unless_it_is_not_said(self):
        labels = {
            InventoryDocument.BUILDING_ENERGY_MODEL: "Building energy model: study.osm",
            InventoryDocument.FEASIBILITY_REPORT: "Feasibility Report: study.osm",
            InventoryDocument.AUDIT_REPORT: "Audit Report: study.osm",
            InventoryDocument.OTHER: "study.osm",
            99: "study.osm",
        }
        for category, label in labels.items():
            self.assertEqual(InventoryDocument(filename="study.osm", category=category).label(), label)

    def test_an_xml_file_opens_with_its_declaration_or_an_element(self):
        self.assertEqual(self.problem("audit.xml", b'<?xml version="1.0"?><a/>'), "")
        self.assertEqual(self.problem("audit.xml", b"\xef\xbb\xbf \n<a/>"), "")
        self.assertEqual(self.problem("audit.xml", b"MZ\x90\x00 an executable"), "The file is not a valid .xml file.")
        self.assertEqual(self.problem("audit.xml", PDF), "The file is not a valid .xml file.")


@override_settings(SEED_AGENT_ENABLED=True)
class FeasibilityReportTests(AgentAdminTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_root_owner()

    def upload(self, name, content, **fields):
        url = reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"upload_inventory_document/?organization_id={self.org.pk}"
        return self.client.put(
            url,
            data=encode_multipart(data={"file": SimpleUploadedFile(name, content), **fields}, boundary=BOUNDARY),
            content_type=MULTIPART_CONTENT,
        )

    def report(self, name="study.docx", content=REPORT):
        response = self.upload(name, content, category="Feasibility Report")
        self.assertEqual(response.status_code, 200, response.content)
        return InventoryDocument.objects.get(property=self.root_view.property, filename=name)

    def test_a_word_feasibility_report_is_kept_with_its_type_and_category(self):
        document = self.report()
        self.assertEqual((document.file_type, document.category), (InventoryDocument.DOCX, InventoryDocument.FEASIBILITY_REPORT))
        detail = self.client.get(reverse("api:v3:properties-detail", args=[self.root_view.id]) + f"?organization_id={self.org.pk}").json()
        listed = detail["property"]["inventory_documents"][0]
        self.assertEqual((listed["file_type"], listed["category"]), ("DOCX", "Feasibility Report"))

    def test_a_pdf_feasibility_report_is_accepted(self):
        self.assertEqual(self.report("study.pdf", PDF).file_type, InventoryDocument.PDF)

    def test_a_feasibility_report_is_a_pdf_or_a_word_document(self):
        response = self.upload("plan.dxf", b"0\nSECTION", category="Feasibility Report")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["message"], "Feasibility Report files must be .docx or .pdf files.")
        self.assertEqual(self.upload("study.docx", REPORT, category="Invoice").status_code, 400)
        self.assertFalse(InventoryDocument.objects.filter(property=self.root_view.property).exists())

    def test_a_file_whose_content_is_not_its_type_is_refused(self):
        response = self.upload("study.docx", PDF, category="Feasibility Report")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["message"], "The file is not a valid .docx file.")
        self.assertEqual(self.upload("audit.pdf", b"MZ\x90\x00").status_code, 400)

    def test_the_agent_reads_and_cites_a_feasibility_report(self):
        document = self.report()
        self.assertEqual(index_document(document, FakeLLM()), "indexed")
        self.assertEqual(list(document.chunks.order_by("seq").values_list("page", flat=True)), [1, 2])
        llm = FakeLLM(chat_replies=[json.dumps({"question": "What does the chiller retrofit cost?", "queries": ["chiller cost"]})])

        events = list(PropertyAgent(llm).ask(self.root_view, "What does the chiller retrofit cost?", []))

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        cited = [source for source in sources if source["kind"] == "document"]
        self.assertEqual(cited[0]["title"], "Feasibility Report: study.docx")
        self.assertEqual(cited[0]["page"], 1)
        self.assertIn("$420,000", llm.stream_calls[0][-1]["content"])

    def test_the_advisor_is_told_to_prefer_a_feasibility_reports_findings(self):
        index_document(self.report(), FakeLLM())
        llm = FakeLLM(tokens=("1. **Magnetic bearing chiller** ", "[2]."))

        list(Advisor(llm).advise(self.root_view))

        self.assertIn("Feasibility Report: study.docx", json.dumps(llm.stream_calls))
        self.assertIn("prefer its findings", llm.stream_calls[0][0]["content"])

    def test_the_agent_documents_list_says_what_a_document_is(self):
        self.report()
        url = reverse("api:v4:agent-documents", kwargs={"property_view_id": self.root_view.id}) + f"?organization_id={self.org.id}"
        listed = self.client.get(url).json()["documents"][0]
        self.assertEqual((listed["file_type"], listed["category"]), ("DOCX", "Feasibility Report"))

    def test_a_reference_library_takes_word_documents_but_not_renamed_files(self):
        url = reverse("api:v4:agent-knowledge-upload") + f"?organization_id={self.org.id}"
        accepted = self.client.post(url, data={"file": SimpleUploadedFile("manual.docx", REPORT), "kind": "trm"})
        self.assertEqual(accepted.status_code, 201, accepted.content)
        refused = self.client.post(url, data={"file": SimpleUploadedFile("manual.docx", b"MZ\x90\x00"), "kind": "trm"})
        self.assertEqual((refused.status_code, refused.json()["message"]), (400, "The file is not a valid .docx file."))
