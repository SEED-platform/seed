"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Finds the buildings that mention something ("which buildings have boilers?") in their elements, measures, documents and
BuildingSync files, only among the property views given, with the evidence for each. The model only chooses the words.
"""

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from django.contrib.postgres.search import SearchQuery
from django.db.models import Q

from seed.agent.redact import redact
from seed.models import BuildingFileChunk, Element, InventoryDocumentChunk
from seed.models.property_measures import PropertyMeasure

MIN_TERM_CHARS = 3  # shorter words match nearly everything
MAX_TERM_CHARS = 40
MAX_TERMS = 10
EVIDENCE_PER_BUILDING = 3
SNIPPET_CHARS = 90  # on either side of the word found in a document

ELEMENT = "element"
MEASURE = "measure"
DOCUMENT = "document"


@dataclass(frozen=True)
class Evidence:
    kind: str  # ELEMENT, MEASURE or DOCUMENT
    text: str


def clean_terms(value) -> list[str]:
    """The words to look for from a model's value (a word, a comma separated string, or a list), without the too short ones"""
    items = value if isinstance(value, list) else str(value or "").split(",")
    terms = (re.sub(r"\s+", " ", str(item)).strip()[:MAX_TERM_CHARS] for item in items[: MAX_TERMS * 2])
    return list(dict.fromkeys(term for term in terms if len(term) >= MIN_TERM_CHARS))[:MAX_TERMS]


def any_term(fields: Iterable[str], terms: Sequence[str]) -> Q:
    """Text with any of the terms as whole words, or their plurals ("installed" is not a mention of LED)"""
    query = Q()
    for term in terms:
        words = rf"(^|[^[:alnum:]]){re.escape(term)}(s|es)?([^[:alnum:]]|$)"
        for name in fields:
            # `icontains` finds the candidates by the trigram indexes, which the regular expression can't use
            query |= Q(**{f"{name}__icontains": term, f"{name}__iregex": words})
    return query


def any_phrase(terms: Sequence[str]) -> Q:
    """Passages with any of the terms as a phrase, in any word form, by their full-text index"""
    query = Q()
    for term in terms:
        query |= Q(search_vector=SearchQuery(term, search_type="phrase", config="english"))
    return query


def snippet(text: str, terms: Sequence[str]) -> str:
    """The words around the first mention, on one line, with credentials masked"""
    position = 0
    # The whole word or its plural, else where a word begins with it, as the full-text search finds its other forms too
    for end in (r"(?:s|es)?(?![^\W_])", ""):
        mentions = [re.search(rf"(?<![^\W_]){re.escape(term)}{end}", text, re.IGNORECASE) for term in terms]
        if any(mentions):
            position = min(mention.start() for mention in mentions if mention)
            break
    start, end = max(0, position - SNIPPET_CHARS), position + SNIPPET_CHARS
    excerpt = re.sub(r"\s+", " ", text[start:end]).strip()
    return redact(("…" if start else "") + excerpt + ("…" if end < len(text) else ""))


def mentioning(views, terms: Sequence[str]) -> set[int]:
    """
    Ids of the properties of the property views that mention any of the terms. `views` is a queryset that the caller has
    already limited to what the user may see, and is the only thing read. Nothing is capped, so "without" is exact too.
    """
    if not terms:
        return set()
    property_ids = views.values("property_id")
    found = set(
        Element.objects.filter(property_id__in=property_ids)
        .filter(any_term(["description", "code__category"], terms))
        .values_list("property_id", flat=True)
        .distinct()
    )
    states = (
        PropertyMeasure.objects.filter(property_state_id__in=views.values("state_id"))
        .filter(any_term(["property_measure_name", "measure__display_name", "description"], terms))
        .values("property_state_id")
    )
    found.update(views.filter(state_id__in=states).values_list("property_id", flat=True))
    found.update(
        InventoryDocumentChunk.objects.filter(document__property_id__in=property_ids)
        .filter(any_phrase(terms))
        .values_list("document__property_id", flat=True)
        .distinct()
    )
    # BuildingSync and HPXML files are on a view's state
    states = (
        BuildingFileChunk.objects.filter(building_file__property_state_id__in=views.values("state_id"))
        .filter(any_phrase(terms))
        .values("building_file__property_state_id")
    )
    found.update(views.filter(state_id__in=states).values_list("property_id", flat=True))
    return found


def evidence(views, terms: Sequence[str]) -> dict[int, list[Evidence]]:
    """
    Property id -> why it mentions the terms, at most EVIDENCE_PER_BUILDING items each. For the few property views an
    answer shows, so each is read on its own.
    """
    found: dict[int, list[Evidence]] = {}

    def add(property_id: int, kind: str, text: str) -> None:
        items = found.setdefault(property_id, [])
        if len(items) < EVIDENCE_PER_BUILDING and not any(item.text == text for item in items):
            items.append(Evidence(kind, text))

    for state_id, property_id in views.values_list("state_id", "property_id"):
        elements = (
            Element.objects.filter(property_id=property_id)
            .filter(any_term(["description", "code__category"], terms))
            .select_related("code")
            .order_by("id")[:EVIDENCE_PER_BUILDING]
        )
        for element in elements:
            label = element.code.display_category
            installed = f", installed {element.installation_date.isoformat()}" if element.installation_date else ""
            what = f"{element.description} ({label})" if element.description else label
            add(property_id, ELEMENT, f"{what}{installed}")

        measures = (
            PropertyMeasure.objects.filter(property_state_id=state_id)
            .filter(any_term(["property_measure_name", "measure__display_name", "description"], terms))
            .select_related("measure")
            .order_by("id")[:EVIDENCE_PER_BUILDING]
        )
        for item in measures:
            add(property_id, MEASURE, item.label)

        chunks = (
            InventoryDocumentChunk.objects.filter(document__property_id=property_id)
            .filter(any_phrase(terms))
            .select_related("document")
            .order_by("document_id", "seq")[:EVIDENCE_PER_BUILDING]
        )
        for chunk in chunks:
            page = f", page {chunk.page}" if chunk.page else ""
            add(property_id, DOCUMENT, f"{chunk.document.label()}{page}: {snippet(chunk.text, terms)}")

        file_chunks = (
            BuildingFileChunk.objects.filter(building_file__property_state_id=state_id)
            .filter(any_phrase(terms))
            .select_related("building_file")
            .order_by("building_file_id", "seq")[:EVIDENCE_PER_BUILDING]
        )
        for chunk in file_chunks:
            name = f"{chunk.building_file.get_file_type_display()} {os.path.basename(chunk.building_file.filename)}"
            add(property_id, DOCUMENT, f"{name}: {snippet(chunk.text, terms)}")

    return {property_id: items for property_id, items in found.items() if items}
