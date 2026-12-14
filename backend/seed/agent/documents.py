"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Reads a property's uploaded documents into searchable passages for the SEED Agent: text is extracted (per page for PDFs, so
answers can cite pages), split into overlapping windows, and embedded when an embedding model is configured. Chunking
follows the seed-agent project.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import numpy as np
from django.conf import settings
from django.db import transaction

from seed.agent.llm import AgentLLM, AgentLLMError, LanguageModel
from seed.agent.metering import UsageMeter
from seed.agent.redact import redact
from seed.agent.status import STATUS_FAILED, STATUS_INDEXED, state
from seed.models import AgentKnowledgeChunk, AgentUsage, InventoryDocument, InventoryDocumentChunk

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MAX_CHUNKS_PER_DOCUMENT = 1500
EMBED_BATCH_SIZE = 32
TEXT_FILE_TYPES = {InventoryDocument.OSM, InventoryDocument.IDF}

STATUS_UNSUPPORTED = "unsupported"


class UnreadableDocumentError(Exception):
    """The document has no text the agent can read; the message is shown to users"""


def is_supported(document: InventoryDocument) -> bool:
    return document.file_type == InventoryDocument.PDF or document.file_type in TEXT_FILE_TYPES


def document_state(document: InventoryDocument) -> tuple[str, str]:
    """(status, error), as `seed.agent.status.state`, or unsupported"""
    return (STATUS_UNSUPPORTED, "") if not is_supported(document) else state(document)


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


def read_pages(document: InventoryDocument) -> list[tuple[str, int | None]]:
    """(text, page number) pairs of a document; text files are a single page without a number"""
    if not document.file:
        raise UnreadableDocumentError("The file is missing.")
    if document.file_type == InventoryDocument.PDF:
        with document.file.open("rb") as handle:
            return list(read_pdf(handle))
    if document.file_type in TEXT_FILE_TYPES:
        with document.file.open("rb") as handle:
            return [(handle.read().decode("utf-8", errors="replace"), None)]
    raise UnreadableDocumentError("This type of document is not read by the agent.")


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


def chunk_pages(pages: Sequence[tuple[str, int | None]]) -> list[tuple[int | None, str]]:
    return [(page, chunk) for text, page in pages for chunk in chunk_text(text)][:MAX_CHUNKS_PER_DOCUMENT]


def vector_to_bytes(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def bytes_to_vector(blob: bytes | memoryview) -> np.ndarray:
    return np.frombuffer(bytes(blob), dtype=np.float32)


def embed_chunks(llm: LanguageModel, chunks: Sequence[InventoryDocumentChunk | AgentKnowledgeChunk]) -> int:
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


def index_document(document: InventoryDocument, llm: LanguageModel | None = None) -> str:
    """
    Read a document into passages, replacing any it had. Returns its status. An unreadable document is marked failed rather
    than raising. If the embedding model is down the passages stay searchable by keyword; reindexing adds the vectors.
    """
    if not is_supported(document):
        return STATUS_UNSUPPORTED
    try:
        pieces = chunk_pages(read_pages(document))
        if not pieces:
            raise UnreadableDocumentError("The document has no text to read (a scanned PDF needs OCR first).")
    except UnreadableDocumentError as exc:
        _save(document, error=str(exc))
        return STATUS_FAILED
    except OSError as exc:
        logger.warning("Could not open inventory document %s: %s", document.pk, exc)
        _save(document, error="The file could not be opened.")
        return STATUS_FAILED

    with transaction.atomic():
        document.chunks.all().delete()
        chunks = InventoryDocumentChunk.objects.bulk_create(
            [InventoryDocumentChunk(document=document, seq=seq, page=page, text=text) for seq, (page, text) in enumerate(pieces)]
        )
        _save(document, error="")
    # Nobody asked for this, so the tokens are the organization's alone
    meter = UsageMeter(document.property.organization_id, None, AgentUsage.INDEXING)
    try:
        embed_chunks(llm or AgentLLM(meter=meter), chunks)
    except AgentLLMError as exc:
        logger.warning("Embedding inventory document %s failed: %s", document.pk, exc)
    finally:
        meter.record()
    return STATUS_INDEXED


def mark_failed(document: InventoryDocument, error: str) -> None:
    _save(document, error=error)


def _save(document: InventoryDocument, *, error: str) -> None:
    document.index_error = error[:500]
    document.indexed_at = None if error else datetime.now(UTC)
    document.save(update_fields=["index_error", "indexed_at"])
