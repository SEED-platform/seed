"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Reads property documents and BuildingSync/HPXML files into overlapping passages (by page for PDFs and Word documents),
embedded when an embedding model is set.
"""

import logging
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from django.conf import settings
from django.db import transaction
from lxml import etree

from seed.agent.llm import AgentLLM, AgentLLMError, LanguageModel
from seed.agent.metering import UsageMeter
from seed.agent.redact import redact
from seed.agent.status import STATUS_FAILED, STATUS_INDEXED, state
from seed.models import AgentUsage, BuildingFile, InventoryDocument
from seed.models.agent import AgentChunk

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MAX_CHUNKS_PER_DOCUMENT = 1500
EMBED_BATCH_SIZE = 32
INSERT_BATCH_SIZE = 1000
TEXT_FILE_TYPES = {InventoryDocument.OSM, InventoryDocument.IDF, InventoryDocument.TXT, InventoryDocument.MD}
XML_FILE_TYPES = (BuildingFile.BUILDINGSYNC, BuildingFile.HPXML)
XML_PATH_NAMES = 4  # the names of the element and its parents that a line of an XML file shows
# Uploaded XML is untrusted: no entities (XXE), DTDs, network access or huge trees
_XML_PARSER = etree.XMLParser(
    resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False, remove_comments=True, remove_pis=True
)

# A .docx is a zip archive: its body is read only if it unpacks to at most this much XML (a zip bomb would not)
MAX_DOCX_XML_BYTES = 50 * 1024 * 1024
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

STATUS_UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Piece:
    """A passage read from a file: a window of a page, or one entry of a catalog"""

    page: int | None
    title: str
    text: str


class UnreadableDocumentError(Exception):
    """The document has no text the agent can read; the message is shown to users"""


def is_supported(document: InventoryDocument) -> bool:
    return (
        document.file_type in (InventoryDocument.PDF, InventoryDocument.DOCX, InventoryDocument.XML)
        or document.file_type in TEXT_FILE_TYPES
    )


def document_state(document: InventoryDocument) -> tuple[str, str]:
    """(status, error), as `seed.agent.status.state`, or unsupported"""
    return (STATUS_UNSUPPORTED, "") if not is_supported(document) else state(document)


def building_file_state(building_file: BuildingFile) -> tuple[str, str]:
    """(status, error) of a BuildingSync or HPXML file, or unsupported for other building files"""
    return state(building_file) if building_file.file_type in XML_FILE_TYPES else (STATUS_UNSUPPORTED, "")


def document_status(document: InventoryDocument) -> str:
    return document_state(document)[0]


def read_pdf(handle) -> list[tuple[str, int]]:
    """(text, page number) of a PDF's first SEED_AGENT_MAX_PDF_PAGES pages. Raises UnreadableDocumentError."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(handle)
        if reader.is_encrypted:
            raise UnreadableDocumentError("The PDF is password protected.")
        pages = []
        for number, page in enumerate(reader.pages, 1):
            if number > settings.SEED_AGENT_MAX_PDF_PAGES:
                logger.info("SEED Agent read only the first %s pages of a PDF", settings.SEED_AGENT_MAX_PDF_PAGES)
                break
            pages.append((page.extract_text() or "", number))
        return pages
    except PyPdfError as exc:
        raise UnreadableDocumentError(f"The PDF could not be read: {exc}"[:500]) from exc


def read_docx(handle) -> list[tuple[str, int | None]]:
    """
    (text, page number) of a Word document's body: its paragraphs, and its tables a row per line ("cell | cell"). Pages are
    where Word marked them when it last laid the file out; a file with no marks is one page without a number. Raises
    UnreadableDocumentError.
    """
    try:
        with zipfile.ZipFile(handle) as archive:
            body_file = archive.getinfo("word/document.xml")
            if body_file.file_size > MAX_DOCX_XML_BYTES:
                raise UnreadableDocumentError("The Word document is too large to read.")
            with archive.open(body_file) as xml:
                root = etree.parse(xml, _XML_PARSER).getroot()
    except (zipfile.BadZipFile, KeyError) as exc:
        raise UnreadableDocumentError("The file is not a Word (.docx) document.") from exc
    except etree.XMLSyntaxError as exc:
        raise UnreadableDocumentError(f"The Word document could not be read: {exc}"[:500]) from exc

    pages: list[list[str]] = [[]]
    body = root.find(f"{_W}body")
    for block in body if body is not None else []:
        if block.tag == f"{_W}p":
            for starts_page, text in _page_pieces(block):
                if starts_page and pages[-1]:
                    pages.append([])
                pages[-1].append(text)
        elif block.tag == f"{_W}tbl":
            for row in block.iter(f"{_W}tr"):
                for starts_page, text in _row_pieces(row):
                    if starts_page and pages[-1]:
                        pages.append([])
                    pages[-1].append(text)
    texts = ["\n".join(line for line in lines if line.strip()) for lines in pages]
    if len(texts) == 1:
        return [(texts[0], None)]
    numbered: list[tuple[str, int | None]] = [(text, number) for number, text in enumerate(texts, 1)]
    return numbered[: settings.SEED_AGENT_MAX_PDF_PAGES]


def _is_page_break(node) -> bool:
    """Whether a run's element is Word's mark of where it last broke the page, or a hard page break"""
    return node.tag == f"{_W}lastRenderedPageBreak" or (node.tag == f"{_W}br" and node.get(f"{_W}type") == "page")


def _page_pieces(paragraph) -> list[tuple[bool, str]]:
    """
    (begins a page, text) of the parts of a paragraph that fall on different pages, in the order of its runs: the text after
    each page break is on the next page, even when the break is in the middle of the paragraph. Breaks with no text between
    them (a hard break that Word also marked) are one.
    """
    begins = [False]
    parts: list[list[str]] = [[]]
    for node in paragraph.iter(f"{_W}t", f"{_W}tab", f"{_W}br", f"{_W}lastRenderedPageBreak"):
        if _is_page_break(node):
            if "".join(parts[-1]).strip():
                begins.append(True)
                parts.append([])
            else:
                begins[-1] = True
        elif node.tag == f"{_W}t":
            parts[-1].append(node.text or "")
        elif node.tag == f"{_W}tab":
            parts[-1].append("\t")
        else:  # a line break
            parts[-1].append("\n")
    return [(begin, "".join(texts)) for begin, texts in zip(begins, parts, strict=True)]


def _row_pieces(row) -> list[tuple[bool, str]]:
    """
    (begins a page, text) of the parts of a table row that fall on different pages: a line "cell | cell" for each page, the
    text after a page break (in any of its cells) being on the next one
    """
    begins = [False]
    pages: list[list[str]] = [[]]  # the text each cell has on each page of the row
    for cell in row.iter(f"{_W}tc"):
        pages[-1].append("")
        for paragraph in cell.iter(f"{_W}p"):
            for begin, text in _page_pieces(paragraph):
                if begin and any(cell_text.strip() for cell_text in pages[-1]):
                    begins.append(True)
                    pages.append([""])
                elif begin:
                    begins[-1] = True
                pages[-1][-1] = f"{pages[-1][-1]} {text}" if pages[-1][-1] else text
    return [(begin, " | ".join(cell_text.strip() for cell_text in cells)) for begin, cells in zip(begins, pages, strict=True)]


def read_pages(document: InventoryDocument) -> list[tuple[str, int | None]]:
    """(text, page number) pairs of a document; text files are a single page without a number"""
    if not document.file:
        raise UnreadableDocumentError("The file is missing.")
    if document.file_type == InventoryDocument.PDF:
        with document.file.open("rb") as handle:
            return list(read_pdf(handle))
    if document.file_type == InventoryDocument.DOCX:
        with document.file.open("rb") as handle:
            return read_docx(handle)
    if document.file_type in TEXT_FILE_TYPES:
        with document.file.open("rb") as handle:
            return [(handle.read().decode("utf-8", errors="replace"), None)]
    if document.file_type == InventoryDocument.XML:
        # an audit report in XML, read as the building's BuildingSync files are, which keeps its entities and DTDs out
        with document.file.open("rb") as handle:
            return [(piece.text, None) for piece in xml_pieces(handle)]
    raise UnreadableDocumentError("This type of document is not read by the agent.")


def xml_pieces(handle) -> list[Piece]:
    """
    The text of an XML file (BuildingSync, HPXML) as lines of "Parent > Element: value", in windows per part of the file (the
    children of BuildingSync's Facility: Sites, Systems, Measures, Reports)
    """
    try:
        root = etree.parse(handle, _XML_PARSER).getroot()
    except etree.XMLSyntaxError as exc:
        raise UnreadableDocumentError(f"The XML could not be read: {exc}"[:500]) from exc
    parts: dict[str, list[str]] = {}
    for element in root.iter():
        text = " ".join((element.text or "").split()) if isinstance(element.tag, str) else ""
        if not text:
            continue
        names = [etree.QName(ancestor).localname for ancestor in reversed(list(element.iterancestors()))][1:]
        names.append(etree.QName(element).localname)
        part = names[2] if len(names) > 2 else names[0]
        parts.setdefault(part, []).append(f"{' > '.join(names[-XML_PATH_NAMES:])}: {text}")
    return [Piece(None, part, window) for part, lines in parts.items() for window in chunk_text("; ".join(lines))]


def read_building_file(building_file: BuildingFile) -> list[Piece]:
    if not building_file.file:
        raise UnreadableDocumentError("The file is missing.")
    with building_file.file.open("rb") as handle:
        return xml_pieces(handle)


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Overlapping windows of the text, with whitespace collapsed"""
    text = " ".join(text.split())
    chunks = []
    start = 0
    while text and start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def chunk_pages(pages: Sequence[tuple[str, int | None]]) -> list[Piece]:
    return [Piece(page, "", chunk) for text, page in pages for chunk in chunk_text(text)]


def vector_to_bytes(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def bytes_to_vector(blob: bytes | memoryview) -> np.ndarray:
    return np.frombuffer(bytes(blob), dtype=np.float32)


def embed_chunks(llm: LanguageModel, chunks: Sequence[AgentChunk]) -> int:
    """Embed the chunks (of documents or knowledge sources, when the agent has an embedding model); returns how many were embedded"""
    if not llm.has_semantic_search:
        return 0
    embedded = 0
    for start in range(0, len(chunks), EMBED_BATCH_SIZE):
        batch = chunks[start : start + EMBED_BATCH_SIZE]
        # Credentials are masked before text goes to the model server, for embeddings as for prompts
        vectors = llm.embed([redact(chunk.text) for chunk in batch])
        for chunk, vector in zip(batch, vectors, strict=True):
            chunk.embedding = vector_to_bytes(vector)
            chunk.embedding_id = llm.embedding_id
        type(batch[0]).objects.bulk_update(batch, ["embedding", "embedding_id"])
        embedded += len(batch)
    return embedded


def embed_pending(owner, llm: LanguageModel) -> int:
    """Embed the owner's passages that have no vector from the model in use; returns how many were embedded"""
    if not llm.has_semantic_search:
        return 0
    pending = owner.chunks.exclude(embedding_id=llm.embedding_id).order_by("seq")
    embedded = 0
    while batch := list(pending[:EMBED_BATCH_SIZE]):
        embedded += embed_chunks(llm, batch)
    return embedded


def index_chunks(
    owner, read: Callable[[], list[Piece]], *, kind: str, limit: int, meter: UsageMeter, llm: LanguageModel | None, empty: str = ""
) -> str:
    """
    Read a property document or a reference source (the owner) into passages, replacing any it had, then embed them. It
    counts as indexed once its passages are stored, which keyword search can use; a model server that is down leaves them
    without vectors until it is read again. An unreadable owner is marked failed rather than raising.
    """
    try:
        pieces = read()[:limit]
        if not pieces:
            raise UnreadableDocumentError(empty or f"The {kind} has no text to read (a scanned PDF needs OCR first).")
    except UnreadableDocumentError as exc:
        mark_failed(owner, str(exc))
        return STATUS_FAILED
    except OSError as exc:
        logger.warning("Could not open SEED Agent %s %s: %s", kind, owner.pk, exc)
        mark_failed(owner, "The file could not be opened.")
        return STATUS_FAILED

    chunk_model, owner_field = owner.chunks.model, owner.chunks.field.name
    titled = any(field.name == "title" for field in chunk_model._meta.get_fields())
    with transaction.atomic():
        owner.chunks.all().delete()
        for start in range(0, len(pieces), INSERT_BATCH_SIZE):
            chunk_model.objects.bulk_create(
                [
                    chunk_model(
                        **{owner_field: owner}, seq=seq, page=piece.page, text=piece.text, **({"title": piece.title} if titled else {})
                    )
                    for seq, piece in enumerate(pieces[start : start + INSERT_BATCH_SIZE], start)
                ]
            )
        _save(owner, error="")
    try:
        embed_pending(owner, llm or AgentLLM(meter=meter))
    except AgentLLMError as exc:
        logger.warning("Embedding SEED Agent %s %s failed: %s", kind, owner.pk, exc)
    finally:
        finish_read(owner)
        meter.record()
    return STATUS_INDEXED


def index_document(document: InventoryDocument, llm: LanguageModel | None = None) -> str:
    """Read a property document into passages (see index_chunks); returns its status"""
    if not is_supported(document):
        return STATUS_UNSUPPORTED
    # Nobody asked for this, so the tokens are the organization's alone
    meter = UsageMeter(document.property.organization_id, None, AgentUsage.INDEXING)
    return index_chunks(
        document, lambda: chunk_pages(read_pages(document)), kind="document", limit=MAX_CHUNKS_PER_DOCUMENT, meter=meter, llm=llm
    )


def index_building_file(building_file: BuildingFile, llm: LanguageModel | None = None) -> str:
    """Read a BuildingSync or HPXML file into passages (see index_chunks), or reuse what was read of its copy; returns its status"""
    if building_file.file_type not in XML_FILE_TYPES or building_file.property_state is None:
        return STATUS_UNSUPPORTED
    meter = UsageMeter(building_file.property_state.organization_id, None, AgentUsage.INDEXING)
    if not _copy_read_twin(building_file):
        return index_chunks(
            building_file,
            lambda: read_building_file(building_file),
            kind="file",
            limit=MAX_CHUNKS_PER_DOCUMENT,
            meter=meter,
            llm=llm,
            empty="The file has no values to read.",
        )
    try:
        # A twin read with an earlier embedding model has its vectors replaced
        embed_pending(building_file, llm or AgentLLM(meter=meter))
    except AgentLLMError as exc:
        logger.warning("Embedding SEED Agent file %s failed: %s", building_file.pk, exc)
    finally:
        finish_read(building_file)
        meter.record()
    return STATUS_INDEXED


def _copy_read_twin(building_file: BuildingFile) -> bool:
    """
    Copy the passages of the same file on another of the organization's states, if it was read: SEED copies a building file to
    each state it merges into, so one upload is read once
    """
    twin = (
        BuildingFile.objects.filter(
            file=building_file.file.name, property_state__organization_id=building_file.property_state.organization_id, index_error=""
        )
        .exclude(pk=building_file.pk)
        .exclude(indexed_at=None)
        .filter(chunks__isnull=False)
        .order_by("-indexed_at")
        .first()
    )
    if twin is None:
        return False
    copy_chunks(building_file, twin)
    return True


def copy_chunks(owner, twin) -> None:
    """Replace the owner's passages with a copy of those of its twin (the same text, already read), vectors included"""
    chunk_model, owner_field = owner.chunks.model, owner.chunks.field.name
    titled = any(field.name == "title" for field in chunk_model._meta.get_fields())
    copied = twin.chunks.order_by("seq").values("seq", "page", "text", "embedding", "embedding_id", *(["title"] if titled else []))
    with transaction.atomic():
        owner.chunks.all().delete()
        batch = []
        for values in copied.iterator(chunk_size=INSERT_BATCH_SIZE):
            batch.append(chunk_model(**{owner_field: owner}, **values))
            if len(batch) == INSERT_BATCH_SIZE:
                chunk_model.objects.bulk_create(batch)
                batch = []
        chunk_model.objects.bulk_create(batch)
        _save(owner, error="")


def finish_read(owner) -> None:
    """
    End the read the owner was asked for. Its passages are searchable (`indexed_at`) as soon as they are stored, but it stays
    marked as requested until embedding ends, so that another reindex does not queue it again meanwhile. A read asked for
    since keeps its mark.
    """
    if owner.index_requested_at is not None:
        ended = type(owner).objects.filter(pk=owner.pk, index_requested_at=owner.index_requested_at).update(index_requested_at=None)
        if ended:
            owner.index_requested_at = None


def mark_failed(owner, error: str) -> None:
    """Record why a document or reference source could not be read"""
    _save(owner, error=error)


def _save(owner, *, error: str) -> None:
    owner.index_error = error[:500]
    owner.indexed_at = None if error else datetime.now(UTC)
    owner.save(update_fields=["index_error", "indexed_at"])
