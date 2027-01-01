"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Finds a property's passages for a question: keyword and semantic rankings fused (reciprocal rank fusion), with
neighbours merged into runs. Passages are read only through the property and view given, never by a client's id.
"""

import os
import re
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

import numpy as np
from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db.models import Count, F, Max

from seed.agent.documents import bytes_to_vector
from seed.agent.llm import AgentLLMError, LanguageModel
from seed.agent.redact import MASK, redact
from seed.lib.superperms.orgs.models import Organization
from seed.models import AgentKnowledgeChunk, AgentKnowledgeSource, BuildingFileChunk, InventoryDocumentChunk, Property, PropertyState

RRF_K = 60  # damping constant from the original reciprocal-rank-fusion paper
ANY_WEIGHT = 0.4  # a keyword list that matched only some of the words is noisier than one matching all of them
QUERY_DECAY = 0.5  # each later query counts 1 / (1 + 0.5 * position) as much as the first
CANDIDATES = 40  # per ranked list
TOP_CHUNKS = 8  # passages kept after fusion
REFERENCE_MANUAL_CHUNKS = 3  # from the library's manuals (TRMs, uploads) ...
REFERENCE_MANUAL_CHARS = 3_000
REFERENCE_CATALOG_CHUNKS = 3  # ... and from its catalogs (TKBL), whose entries are short
REFERENCE_CATALOG_CHARS = 1_200
NEIGHBOUR_TOP = 3  # the best passages also bring along the one before and after
CONTEXT_CHARS = 9_000  # roughly 2-3k tokens of excerpts from the property's documents; a local model's context is small
MIN_KEYWORD_RESULTS = 5  # fewer matches for all the words than this are topped up with matches for any of them
MIN_EMBEDDED = 0.9  # semantic search of a body of text waits until this share of it has vectors, so it isn't skewed to the part that does
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
# Vectors of large bodies of text (a reference library) are kept in this process between questions, a few at a time
MATRIX_CACHE_ENTRIES = 6
MATRIX_CACHE_MIN_ROWS = 500
_matrices: OrderedDict[tuple, tuple[list[int], np.ndarray]] = OrderedDict()
_matrices_lock = threading.Lock()


@dataclass
class Passage:
    owner_id: int  # the document or knowledge source it is from
    title: str
    page: int | None
    text: str
    kind: str = "document"  # or "building_file", "reference"
    focus: int = 0  # where in the text the passage that was found begins, after any neighbour brought along before it


@dataclass(frozen=True)
class ChunkScope:
    """How to read a kind of passage: through which relation, what to call it, and whether neighbours continue each other"""

    relation: str
    kind: str
    title: Callable
    continues: Callable


PROPERTY_DOCUMENTS = ChunkScope("document", "document", lambda chunk: chunk.document.label(), lambda _chunk: True)
BUILDING_FILES = ChunkScope(
    "building_file",
    "building_file",
    lambda chunk: (
        f"{chunk.building_file.get_file_type_display()} file {os.path.basename(chunk.building_file.filename)}"
        + (f" ({chunk.title})" if chunk.title else "")
    ),
    lambda _chunk: True,
)
# A catalog's neighbouring entries are unrelated, while a manual's continue each other
REFERENCE = ChunkScope(
    "source",
    "reference",
    lambda chunk: f"{chunk.source.name}: {chunk.title}" if chunk.title else chunk.source.name,
    lambda chunk: not chunk.title and chunk.source.kind != AgentKnowledgeSource.TKBL,
)


def property_chunks(property: Property):  # noqa: A002 (the model's name)
    """The readable passages of a property's documents: the only way retrieval reaches them"""
    return InventoryDocumentChunk.objects.filter(document__property=property, document__index_error="").exclude(document__indexed_at=None)


def building_file_chunks(state: PropertyState):
    """The readable passages of the BuildingSync and HPXML files on a property view's state: the only way retrieval reaches them"""
    return BuildingFileChunk.objects.filter(building_file__property_state=state, building_file__index_error="").exclude(
        building_file__indexed_at=None
    )


def knowledge_chunks(organization: Organization):
    """The readable passages of an organization's knowledge sources: the only way retrieval reaches them, never another's"""
    return AgentKnowledgeChunk.objects.filter(source__organization=organization, source__index_error="").exclude(source__indexed_at=None)


def query_weight(position: int) -> float:
    return 1.0 / (1.0 + QUERY_DECAY * position)


def fuse[T](rankings: Sequence[Sequence[T]], weights: Sequence[float] | None = None) -> list[T]:
    """Reciprocal rank fusion of ranked id lists, best first (ids are ints, or (kind, int) across kinds of passage)"""
    scores: dict[T, float] = defaultdict(float)
    for index, ranking in enumerate(rankings):
        weight = weights[index] if weights else 1.0
        for rank, item in enumerate(ranking):
            scores[item] += weight / (RRF_K + rank + 1)
    return sorted(scores, key=lambda item: (-scores[item], item))


def keyword_ranking(chunks, query: str) -> tuple[list[int], str]:
    """Passage ids best first for a keyword query, and whether all ("all") or only some ("any") of the words matched"""
    words = _WORD.findall(query)
    if not words:
        return [], "any"
    for mode in ("all", "any"):
        search = SearchQuery(words[0], config="english")
        for word in words[1:]:
            search = (search & SearchQuery(word, config="english")) if mode == "all" else (search | SearchQuery(word, config="english"))
        # the match uses the GIN index on the stored vector; only the matches are ranked
        ids = list(
            chunks.filter(search_vector=search)
            .annotate(rank=SearchRank(F("search_vector"), search))
            .order_by("-rank", "id")
            .values_list("id", flat=True)[:CANDIDATES]
        )
        if len(ids) >= MIN_KEYWORD_RESULTS or mode == "any":
            return ids, mode
    return [], "any"


def embedded_matrix(chunks, embedding_id: str) -> tuple[list[int], np.ndarray | None]:
    """
    (ids, one row of vector per id) of the passages embedded by the model. A large set is cached until a passage is added,
    removed or embedded, which changes its count or newest id (ids only grow).
    """
    embedded = chunks.filter(embedding_id=embedding_id).exclude(embedding=None)
    size = embedded.aggregate(count=Count("id"), newest=Max("id"))
    if not size["count"]:
        return [], None
    sql, params = embedded.values("id").query.sql_with_params()
    key = (sql, tuple(map(str, params)), size["count"], size["newest"])
    with _matrices_lock:
        if key in _matrices:
            _matrices.move_to_end(key)
            return _matrices[key]
    rows = list(embedded.order_by("id").values_list("id", "embedding"))
    found = ([row_id for row_id, _ in rows], np.stack([bytes_to_vector(blob) for _, blob in rows]))
    if len(rows) >= MATRIX_CACHE_MIN_ROWS:
        with _matrices_lock:
            _matrices[key] = found
            while len(_matrices) > MATRIX_CACHE_ENTRIES:
                _matrices.popitem(last=False)
    return found


def vector_rankings(chunks, llm: LanguageModel, texts: Sequence[str]) -> list[list[int]]:
    """For each text, passage ids best first by similarity to it, among those embedded by the model now in use"""
    ids, matrix = embedded_matrix(chunks, llm.embedding_id)
    if matrix is None:
        return []
    queries = llm.embed(list(texts), query=True)
    if matrix.shape[1] != queries.shape[1]:
        return []
    return [[ids[index] for index in np.argsort(-(matrix @ query))[:CANDIDATES]] for query in queries]


def fused_ranking(
    chunks, llm: LanguageModel, question: str, queries: Sequence[str], notes: list[str], *, semantic_search: bool | None = None
) -> list[int]:
    """Passage ids best first from the keyword searches of each query and the semantic searches of them and the question"""
    keyword: list[tuple[list[int], float]] = []
    for position, query in enumerate(queries):
        ranking, mode = keyword_ranking(chunks, query)
        if ranking:
            keyword.append((ranking, (1.0 if mode == "all" else ANY_WEIGHT) * query_weight(position)))

    semantic: list[list[int]] = []
    if not llm.has_semantic_search:
        notes.append("No embedding model is configured; using keyword search only.")
    elif semantic_search is False:
        notes.append("The reference library is still being embedded; using keyword search only.")
    else:
        try:
            semantic = vector_rankings(chunks, llm, list(dict.fromkeys([question, *queries])))
        except AgentLLMError as exc:
            notes.append(f"Semantic search is unavailable ({exc}); using keyword search only.")

    lists = list(keyword)
    if semantic:
        # Keyword and semantic evidence count equally in total, however many queries each side ran
        target = sum(weight for _, weight in keyword) or 1.0
        decay = [query_weight(position) for position in range(len(semantic))]
        lists += [(ranking, target * weight / sum(decay)) for ranking, weight in zip(semantic, decay, strict=True)]
    return fuse([ranking for ranking, _ in lists], [weight for _, weight in lists])


def runs(seqs: Sequence[int]) -> Iterator[list[int]]:
    """Group sorted passage numbers into runs of consecutive ones"""
    run: list[int] = []
    for seq in seqs:
        if run and seq != run[-1] + 1:
            yield run
            run = []
        run.append(seq)
    if run:
        yield run


def build_passages(chunks, chunk_ids: Sequence[int], scope: ChunkScope, budget: int) -> list[Passage]:
    """
    The passages with their neighbours, merged per document or source, in order of their best passage, within the character
    budget. Passages that don't continue their neighbours (a catalog's entries) stand alone.
    """
    return within_budget(ranked_passages(chunks, chunk_ids, scope), budget)


def redacted(text: str, focus: int) -> tuple[str, int]:
    """
    The text with credentials masked, and where its part from `focus` on now begins. Masked before anything is cut from it, as
    what makes a value a credential ("password:") may be before the cut; a mask over the cut is part of what follows.
    """
    masked = redact(text)
    # From `focus` on both are the same, but for a credential that began before it
    kept = len(os.path.commonprefix([masked[::-1], redact(text[focus:])[::-1]]))  # noqa: RUF071 (by character, not by path)
    start = len(masked) - kept
    return masked, start - len(MASK) if start and masked[:start].endswith(MASK) else start


def ranked_passages(chunks, chunk_ids: Sequence[int], scope: ChunkScope, ranks: dict[int, int] | None = None) -> list[tuple[int, Passage]]:
    """(rank, passage) of the passages with their neighbours; `ranks` gives each id's rank among other kinds' too"""
    owner = f"{scope.relation}_id"
    best = {chunk.id: chunk for chunk in chunks.filter(id__in=chunk_ids).select_related(scope.relation)}
    wanted: dict[int, set[int]] = {}  # owner id -> passage numbers
    found: dict[int, dict[int, int]] = {}  # owner id -> passage number -> rank, of those that were found (not neighbours)
    ranked: list[tuple[int, Passage]] = []
    for position, chunk_id in enumerate(chunk_ids):
        rank = ranks[chunk_id] if ranks else position
        if chunk_id not in best:
            continue
        chunk = best[chunk_id]
        if not scope.continues(chunk):
            ranked.append((rank, Passage(getattr(chunk, owner), scope.title(chunk), chunk.page, chunk.text, scope.kind)))
            continue
        found.setdefault(getattr(chunk, owner), {})[chunk.seq] = rank
        seqs = wanted.setdefault(getattr(chunk, owner), set())
        seqs.add(chunk.seq)
        if rank < NEIGHBOUR_TOP:
            seqs.update((chunk.seq - 1, chunk.seq + 1))

    for owner_id, seqs in wanted.items():
        rows = {
            chunk.seq: chunk for chunk in chunks.filter(**{owner: owner_id, "seq__in": seqs}).select_related(scope.relation).order_by("seq")
        }
        for run in runs(sorted(rows)):
            # A run ranks as its own best passage does, not as its source's, and is cited by that passage's page
            rank, seq = min((found[owner_id][seq], seq) for seq in run if seq in found[owner_id])
            focus = sum(len(rows[before].text) + 1 for before in run if before < seq)
            text = "\n".join(rows[seq].text for seq in run)
            text, focus = redacted(text, focus)
            ranked.append((rank, Passage(owner_id, scope.title(rows[seq]), rows[seq].page, text, scope.kind, focus)))

    return ranked


def within_budget(ranked: Sequence[tuple[int, Passage]], budget: int) -> list[Passage]:
    """The best passages first, cut to the character budget. One too long starts at the passage that was found"""
    kept, used = [], 0
    for _, passage in sorted(ranked, key=lambda item: item[0]):
        room = budget - used
        if room < 300:
            break
        if len(passage.text) > room:
            passage.text, passage.focus = passage.text[passage.focus :][:room], 0
        kept.append(passage)
        used += len(passage.text)
    return kept


def retrieve(
    property: Property,  # noqa: A002
    llm: LanguageModel,
    question: str,
    queries: Sequence[str],
    state: PropertyState | None = None,
) -> tuple[list[Passage], list[str]]:
    """
    (passages, notes) for a question about a property's documents and, with the state of a property view, its BuildingSync and
    HPXML files, ranked together; notes explain any degraded mode
    """
    notes: list[str] = []
    kinds = [(property_chunks(property), PROPERTY_DOCUMENTS)]
    if state is not None:
        kinds.append((building_file_chunks(state), BUILDING_FILES))
    rankings = []
    for chunks, scope in kinds:
        kind_notes: list[str] = []
        rankings.append([(scope.kind, chunk_id) for chunk_id in fused_ranking(chunks, llm, question, queries, kind_notes)])
        notes.extend(note for note in kind_notes if note not in notes)
    best = fuse(rankings)[:TOP_CHUNKS]
    if not best:
        return [], notes
    ranks = {item: rank for rank, item in enumerate(best)}
    ranked = []
    for chunks, scope in kinds:
        ids = [chunk_id for kind, chunk_id in best if kind == scope.kind]
        ranked.extend(ranked_passages(chunks, ids, scope, {chunk_id: ranks[(scope.kind, chunk_id)] for chunk_id in ids}))
    return within_budget(ranked, CONTEXT_CHARS), notes


def retrieve_reference(
    organization: Organization, llm: LanguageModel, question: str, queries: Sequence[str]
) -> tuple[list[Passage], list[str]]:
    """
    (passages, notes) from the organization's own reference library (TKBL, TRMs, uploads), for a question about one of
    its properties. Manuals and catalog entries are searched apart, so a question about measures gets both a manual's method
    and the catalog's candidate measures. Nothing outside the organization is ever read.
    """
    notes: list[str] = []
    library = knowledge_chunks(organization)
    parts = (
        (library.exclude(source__kind=AgentKnowledgeSource.TKBL), REFERENCE_MANUAL_CHUNKS, REFERENCE_MANUAL_CHARS),
        (library.filter(source__kind=AgentKnowledgeSource.TKBL), REFERENCE_CATALOG_CHUNKS, REFERENCE_CATALOG_CHARS),
    )
    passages: list[Passage] = []
    for chunks, top, budget in parts:
        total = chunks.count()
        if not total:
            continue
        embedded = chunks.filter(embedding_id=llm.embedding_id).count() if llm.has_semantic_search else 0
        part_notes: list[str] = []
        ranking = fused_ranking(chunks, llm, question, queries, part_notes, semantic_search=embedded / total >= MIN_EMBEDDED)
        notes.extend(note for note in part_notes if note not in notes)
        if ranking:
            passages.extend(build_passages(chunks, ranking[:top], REFERENCE, budget))
    return passages, notes
