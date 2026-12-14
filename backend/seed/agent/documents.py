"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Reads a property's uploaded documents into searchable passages for the SEED Agent: text is extracted (per page for PDFs, so
answers can cite pages), split into overlapping windows, and embedded when an embedding model is configured. Chunking
follows the seed-agent project.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from django.conf import settings
from django.db import transaction

from seed.agent.llm import AgentLLM, AgentLLMError, LanguageModel
from seed.agent.metering import UsageMeter
from seed.agent.redact import redact
from seed.agent.status import STATUS_FAILED, STATUS_INDEXED, state
from seed.models import AgentUsage, InventoryDocument
from seed.models.agent import AgentChunk

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MAX_CHUNKS_PER_DOCUMENT = 1500
EMBED_BATCH_SIZE = 32
INSERT_BATCH_SIZE = 1000
TEXT_FILE_TYPES = {InventoryDocument.OSM, InventoryDocument.IDF}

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


def index_chunks(owner, read: Callable[[], list[Piece]], *, kind: str, limit: int, meter: UsageMeter, llm: LanguageModel | None) -> str:
    """
    Read a property document or a reference source (the owner) into passages, replacing any it had, then embed them. It
    counts as indexed once its passages are stored, which keyword search can use; a model server that is down leaves them
    without vectors until it is read again. An unreadable owner is marked failed rather than raising.
    """
    try:
        pieces = read()[:limit]
        if not pieces:
            raise UnreadableDocumentError(f"The {kind} has no text to read (a scanned PDF needs OCR first).")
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


def mark_failed(owner, error: str) -> None:
    """Record why a document or reference source could not be read"""
    _save(owner, error=error)


def _save(owner, *, error: str) -> None:
    owner.index_error = error[:500]
    owner.indexed_at = None if error else datetime.now(UTC)
    owner.save(update_fields=["index_error", "indexed_at"])
