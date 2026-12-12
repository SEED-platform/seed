"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Reference knowledge for an organization's SEED Agent: the ESTCP TKBL measure catalog, technical reference manuals (TRMs) such
as the New York State TRM (also as an export of measures), and any other text an organization's owner uploads. The defaults are
those of the seed-agent project (its TKBL lookup and its TRM library).

Data isolation: a source belongs to one organization and so do its passages. Defaults are copied into each organization that
adds them, and nothing is read across organizations.
"""

import csv
import gzip
import io
import json
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import transaction

from seed.agent.documents import EMBED_BATCH_SIZE, UnreadableDocumentError, chunk_text, embed_chunks
from seed.agent.llm import AgentLLM, AgentLLMError, LanguageModel
from seed.agent.metering import UsageMeter
from seed.lib.superperms.orgs.models import Organization
from seed.models import AgentKnowledgeChunk, AgentKnowledgeSource, AgentUsage

logger = logging.getLogger(__name__)

BUNDLED_DIR = Path(__file__).parent / "defaults"
ALLOWED_EXTENSIONS = ("pdf", "txt", "md", "json", "csv")
MAX_CHUNKS_PER_SOURCE = 20_000
INSERT_BATCH_SIZE = 1000
_PAGE_MARKER = re.compile(r"\f\[page (\d+)\]\n")
_TITLE_FIELDS = ("name", "title", "measure_name", "measure", "id")

STATUS_PENDING = "pending"
STATUS_INDEXED = "indexed"
STATUS_FAILED = "failed"


@dataclass(frozen=True)
class Piece:
    """A passage read from a source: one entry of a catalog, or a window of a manual's page"""

    page: int | None
    title: str
    text: str


@dataclass(frozen=True)
class DefaultKnowledge:
    key: str
    name: str
    kind: int
    description: str
    read: Callable[[], list[Piece]]


# --- the TKBL catalog ---------------------------------------------------------------------------------------------------


def _clean(value: Any) -> str:
    text = " ".join(str(value).split())
    return "" if text.lower() == "nan" else text


def _records(frame) -> list[dict[str, str]]:
    return [{str(key).lstrip("\ufeff"): _clean(value) for key, value in row.items()} for row in frame.to_dict("records")]


def tkbl_pieces() -> list[Piece]:
    """Every entry of the TKBL library (shipped in the `tkbl` package): measures, projects, products, federal standards"""
    from tkbl import tkbl as library

    pieces: list[Piece] = []

    for row in _records(library.df_BSYNC):
        name = row.get("eem_name", "")
        if not name:
            continue
        description = next((value for key, value in row.items() if key.startswith("Unnamed") and value), "")
        code = row.get("lvl4_uni_code") or row.get("uni_code_manual", "")
        text = f"BuildingSync energy efficiency measure (EEM): {name}."
        if row.get("cat_lev1"):
            text += f" Category: {row['cat_lev1']}."
        if code:
            text += f" UNIFORMAT system {code}" + (f" ({description})." if description else ".")
        pieces.append(Piece(None, f"BuildingSync EEM: {name}"[:255], text))

    for row in _records(library.df_ESTCP):
        title = row.get("title", "")
        if not title:
            continue
        text = f"ESTCP demonstration project: {title}. UNIFORMAT system {row.get('uniformat code', '')} ({row.get('uniformat description', '')})."
        if row.get("url"):
            text += f" More: {row['url']}"
        pieces.append(Piece(None, f"ESTCP project: {title}"[:255], text))

    for row in _records(library.df_SFTool):
        category = " / ".join(part for part in (row.get("category", ""), row.get("subcategory", "")) if part)
        if not category:
            continue
        text = (
            f"Federal green procurement product category (SFTool): {category}. "
            f"UNIFORMAT system {row.get('uniformat code', '')} ({row.get('uniformat description', '')})."
        )
        if row.get("url"):
            text += f" More: {row['url']}"
        pieces.append(Piece(None, f"SFTool product: {category}"[:255], text))

    seen: set[tuple[str, str]] = set()
    for frame in (library.df_FedBPS, library.df_BPS_A1, library.df_BPS_A2):
        for row in _records(frame):
            existing, measure = row.get("Pre-existing System", ""), row.get("Federal BPS Prescriptive Measures", "")
            if not (existing and measure) or (existing.lower(), measure.lower()) in seen:
                continue
            seen.add((existing.lower(), measure.lower()))
            text = (
                f"Federal building performance standard (BPS) prescriptive measure. Pre-existing system: {existing} "
                f"(UNIFORMAT {row.get('preexisting-uniformat', '')}). Prescriptive measure: {measure} "
                f"(UNIFORMAT {row.get('prescriptive-uniformat', '')})."
            )
            if row.get("Considerations"):
                text += f" Considerations: {row['Considerations']}"
            pieces.append(Piece(None, f"Federal BPS: replace {existing}"[:255], text))
    return pieces


# --- manuals and uploads --------------------------------------------------------------------------------------------------


def _windows(page: int | None, text: str, title: str = "") -> list[Piece]:
    return [Piece(page, title, window) for window in chunk_text(text)]


def page_text_pieces(text: str) -> list[Piece]:
    """Windows of the text of a manual whose pages start with a `\\f[page N]` line (the format of the bundled TRM)"""
    parts = _PAGE_MARKER.split(text)
    # [text before the first marker, page number, page text, page number, page text, ...]
    pieces = _windows(None, parts[0]) if parts[0].strip() else []
    for number, page_text in zip(parts[1::2], parts[2::2], strict=True):
        pieces.extend(_windows(int(number), page_text))
    return pieces


def _flatten(value: Any, label: str = "") -> list[str]:
    """Lines of "path: value" for the leaves of parsed JSON"""
    if isinstance(value, dict):
        return [line for key, item in value.items() for line in _flatten(item, f"{label}.{key}" if label else str(key))]
    if isinstance(value, list):
        return [line for index, item in enumerate(value, 1) for line in _flatten(item, f"{label}[{index}]")]
    return [] if value in (None, "") else [f"{label}: {value}"]


def _record_title(record: Any, fallback: str) -> str:
    if isinstance(record, dict):
        for field in _TITLE_FIELDS:
            if isinstance(record.get(field), str | int) and str(record[field]).strip():
                return str(record[field]).strip()[:255]
    return fallback


def json_pieces(data: Any, name: str) -> list[Piece]:
    """One entry per record of a JSON export of measures (a list of them, or an object with one list), else windows"""
    if isinstance(data, dict) and sum(isinstance(value, list) for value in data.values()) == 1:
        records = next(value for value in data.values() if isinstance(value, list))
    else:
        records = data if isinstance(data, list) else [data]
    pieces: list[Piece] = []
    for index, record in enumerate(records, 1):
        title = _record_title(record, f"{name} #{index}")
        text = " ".join(_flatten(record))
        pieces.extend(_windows(None, f"{title}. {text}" if text else title, title))
    return pieces


def csv_pieces(text: str, name: str) -> list[Piece]:
    """One entry per row of a CSV file, as "column: value" pairs"""
    rows = csv.DictReader(io.StringIO(text))
    pieces: list[Piece] = []
    for index, row in enumerate(rows, 1):
        pairs = [f"{key}: {value}" for key, value in row.items() if key and value and value.strip()]
        if pairs:
            title = _record_title(row, f"{name} row {index}")
            pieces.extend(_windows(None, "; ".join(pairs), title))
    return pieces


def read_file_pieces(filename: str, handle) -> list[Piece]:
    """The passages of an uploaded or default file, by its type. Raises UnreadableDocumentError."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    name = filename.rsplit(".", 1)[0]
    try:
        if extension == "pdf":
            from pypdf import PdfReader
            from pypdf.errors import PyPdfError

            try:
                reader = PdfReader(handle)
                if reader.is_encrypted:
                    raise UnreadableDocumentError("The PDF is password protected.")
                return [piece for number, page in enumerate(reader.pages, 1) for piece in _windows(number, page.extract_text() or "")]
            except PyPdfError as exc:
                raise UnreadableDocumentError(f"The PDF could not be read: {exc}"[:500]) from exc
        text = handle.read().decode("utf-8-sig", errors="replace")
        if extension == "json":
            try:
                return json_pieces(json.loads(text), name)
            except ValueError as exc:
                raise UnreadableDocumentError("The file is not valid JSON.") from exc
        if extension == "csv":
            return csv_pieces(text, name)
        if _PAGE_MARKER.search(text):
            return page_text_pieces(text)
        return _windows(None, text)
    except (OSError, EOFError) as exc:
        raise UnreadableDocumentError("The file could not be read.") from exc


# --- the defaults ---------------------------------------------------------------------------------------------------------


def _read_bundled(path: Path) -> list[Piece]:
    with path.open("rb") as handle:
        return read_file_pieces(path.name.removesuffix(".gz"), io.BytesIO(gzip.decompress(handle.read())))


def default_sources() -> dict[str, DefaultKnowledge]:
    """What an organization owner can add with one click: the TKBL catalog, the bundled TRM, and files in the defaults directory"""
    defaults = {
        "tkbl": DefaultKnowledge(
            "tkbl",
            "ESTCP Technology Knowledge Base Library (TKBL)",
            AgentKnowledgeSource.TKBL,
            "BuildingSync energy efficiency measures, ESTCP demonstration projects, federal green procurement products and "
            "federal building performance standard measures, by UNIFORMAT system.",
            tkbl_pieces,
        ),
        "nys-trm-v13": DefaultKnowledge(
            "nys-trm-v13",
            "New York State Technical Resource Manual (TRM) v13",
            AgentKnowledgeSource.TRM,
            "Deemed savings methods, inputs, baselines, and measure lives for efficiency measures (1,167 pages).",
            lambda: _read_bundled(BUNDLED_DIR / "nys-trm-v13.txt.gz"),
        ),
    }
    directory = Path(settings.SEED_AGENT_DEFAULT_KNOWLEDGE_DIR) if settings.SEED_AGENT_DEFAULT_KNOWLEDGE_DIR else None
    if directory and directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix.lower().lstrip(".") in ALLOWED_EXTENSIONS:
                key = f"file:{path.name}"[:100]
                kind = AgentKnowledgeSource.TRM
                defaults[key] = DefaultKnowledge(
                    key,
                    path.stem.replace("_", " ").replace("-", " "),
                    kind,
                    f"File {path.name} from this server's defaults directory.",
                    lambda path=path: _read_file(path),
                )
    return defaults


def _read_file(path: Path) -> list[Piece]:
    with path.open("rb") as handle:
        return read_file_pieces(path.name, handle)


class UnknownDefaultError(ValueError):
    """The key is not one of the default sources"""


def add_defaults(organization: Organization, keys: Iterable[str], user=None) -> tuple[list[AgentKnowledgeSource], list[str]]:
    """Give the organization its own copy of the default sources; (the sources created, the keys it already had)"""
    defaults = default_sources()
    created: list[AgentKnowledgeSource] = []
    skipped: list[str] = []
    for key in dict.fromkeys(keys):
        if key not in defaults:
            raise UnknownDefaultError(key)
        source, was_created = AgentKnowledgeSource.objects.get_or_create(
            organization=organization,
            default_key=key,
            defaults={"name": defaults[key].name, "kind": defaults[key].kind, "uploaded_by": user},
        )
        if was_created:
            created.append(source)
        else:
            skipped.append(key)
    return created, skipped


# --- reading a source into passages ---------------------------------------------------------------------------------------


def source_status(source: AgentKnowledgeSource) -> str:
    if source.index_error:
        return STATUS_FAILED
    return STATUS_INDEXED if source.indexed_at else STATUS_PENDING


def read_source(source: AgentKnowledgeSource) -> list[Piece]:
    if source.default_key:
        defaults = default_sources()
        if source.default_key not in defaults:
            raise UnreadableDocumentError("This default is no longer offered by the server.")
        return defaults[source.default_key].read()
    if not source.file:
        raise UnreadableDocumentError("The file is missing.")
    with source.file.open("rb") as handle:
        return read_file_pieces(source.filename or source.file.name, handle)


def _save_state(source: AgentKnowledgeSource, *, error: str) -> None:
    source.index_error = error[:500]
    source.indexed_at = None if error else datetime.now(UTC)
    source.save(update_fields=["index_error", "indexed_at"])


def index_source(source: AgentKnowledgeSource, llm: LanguageModel | None = None) -> str:
    """
    Read a source into passages, replacing any it had, then embed them. The source counts as indexed once its passages are
    stored (they can be searched by keyword); embedding then adds the vectors batch by batch. An unreadable source is
    marked failed rather than raising, and an embedding model that is down leaves the passages without vectors.
    """
    try:
        pieces = read_source(source)[:MAX_CHUNKS_PER_SOURCE]
        if not pieces:
            raise UnreadableDocumentError("The source has no text to read (a scanned PDF needs OCR first).")
    except UnreadableDocumentError as exc:
        _save_state(source, error=str(exc))
        return STATUS_FAILED
    except OSError as exc:
        logger.warning("Could not open agent knowledge source %s: %s", source.pk, exc)
        _save_state(source, error="The file could not be opened.")
        return STATUS_FAILED

    with transaction.atomic():
        source.chunks.all().delete()
        for start in range(0, len(pieces), INSERT_BATCH_SIZE):
            AgentKnowledgeChunk.objects.bulk_create(
                [
                    AgentKnowledgeChunk(source=source, seq=seq, page=piece.page, title=piece.title, text=piece.text)
                    for seq, piece in enumerate(pieces[start : start + INSERT_BATCH_SIZE], start)
                ]
            )
        _save_state(source, error="")

    # Whoever added the source is charged for reading it; a default added by no known user is the organization's alone
    meter = UsageMeter(source.organization_id, source.uploaded_by_id, AgentUsage.INDEXING)
    try:
        embed_source(source, llm, meter)
    except AgentLLMError as exc:
        logger.warning("Embedding agent knowledge source %s failed: %s", source.pk, exc)
    finally:
        meter.record()
    return STATUS_INDEXED


def embed_source(source: AgentKnowledgeSource, llm: LanguageModel | None = None, meter: UsageMeter | None = None) -> int:
    """Embed the source's passages that have no vector from the model in use; returns how many were embedded"""
    llm = llm or AgentLLM(meter=meter)
    if not llm.has_semantic_search:
        return 0
    pending = source.chunks.exclude(embedding_id=llm.embedding_id).order_by("seq")
    embedded = 0
    while batch := list(pending[:EMBED_BATCH_SIZE]):
        embedded += embed_chunks(llm, batch)
    return embedded
