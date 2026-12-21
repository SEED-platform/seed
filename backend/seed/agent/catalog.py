"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

A catalog of the questions the SEED Agent can answer, and that people would like it to, kept as YAML files in `questions/` so
that experts can read, review and extend it and tests can hold the agent to it. A question is a node of a map: what it asks, which
kind of answer it needs (its intent), what must be true of an organization for it to make sense (`requires`), what the agent
should make of it (`expected`), and which questions it leads on to (`leads_to`). A person's review of a question is kept apart in
`reviews.yaml`, so that making the generated drafts again never loses a decision.
"""

import datetime as dt
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from seed.agent.metrics import ENERGY_USE, METRICS
from seed.agent.org_agent import ALLOWED_OPS, LABEL_FIELD, SEARCH_FIELD
from seed.agent.reports import REPORT_KINDS

QUESTIONS_DIR = Path(__file__).parent / "questions"
CONCEPTS_FILE = "concepts.yaml"
REVIEWS_FILE = "reviews.yaml"
GENERATED_FILE = "generated.yaml"
NOT_TOPICS = {CONCEPTS_FILE, REVIEWS_FILE, GENERATED_FILE}

# Each agent answers some kinds of question: the inventory agent finds buildings, the property agent answers about one
INTENTS_OF = {
    "inventory": ("filter", "search", "report", "benchmark"),
    "property": ("record", "documents", "chart", "advice", "reference", "benchmark"),
}
PREFIX = {"inventory": "inv", "property": "prop"}
SUPPORT = ("supported", "partial", "planned")  # answered today, answered with a caveat, or wanted
STATUSES = ("draft", "approved", "needs-work", "rejected")  # what a reviewer decided
INTEREST = ("high", "medium", "low")  # how likely someone is to want it
AUDIENCES = ("analyst", "program-manager", "building-owner", "auditor", "policy")
FACTS = ("meters", "labels", "access_levels", "documents", "elements", "measures", "building_files", "cycles>=2")
COLUMN_FACT = re.compile(r"^(column|extra):([a-z0-9_]+)$")
ID = re.compile(r"^(inv|prop)\.[a-z0-9-]+\.[a-z0-9_.-]+$")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
QUESTION_KEYS = {
    "id",
    "text",
    "intent",
    "support",
    "interest",
    "audience",
    "tags",
    "requires",
    "expected",
    "check",
    "leads_to",
    "variants",
    "status",
    "reviewer",
    "reviewed",
    "notes",
}
GENERATED_KEYS = QUESTION_KEYS | {"agent", "topic"}
TOPIC_KEYS = {"topic", "agent", "title", "summary", "questions"}
REVIEW_KEYS = {"status", "reviewer", "date", "notes"}
MIN_TEXT_CHARS = 8
MAX_TEXT_CHARS = 200
PERCENT_OPS = {"top_percent", "bottom_percent"}
NO_VALUE_OPS = {"is_blank", "not_blank", "is_true", "is_false"}
LIST_OPS = {"contains_any", "mentions", "not_mentions", "has_label", "not_label"}


@dataclass(frozen=True)
class Issue:
    level: str  # error or warning
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level.upper():7} {self.where}: {self.message}"


@dataclass(frozen=True)
class Edge:
    id: str
    why: str


@dataclass
class Question:
    id: str
    agent: str
    topic: str
    text: str
    intent: str
    support: str = "supported"
    interest: str = "medium"
    audience: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    expected: dict | None = None
    check: str = "manual"  # auto when `expected` says what the agent should make of it, which a test can hold it to
    leads_to: tuple[Edge, ...] = ()
    variants: tuple[str, ...] = ()
    status: str = "draft"
    reviewer: str = ""
    reviewed: str = ""
    notes: str = ""
    source: str = "curated"  # curated by hand, or generated
    file: str = ""


@dataclass
class Topic:
    name: str
    agent: str
    title: str
    summary: str
    file: str


@dataclass
class Catalog:
    topics: dict[str, Topic] = field(default_factory=dict)
    questions: list[Question] = field(default_factory=list)
    concepts: dict[str, Any] = field(default_factory=dict)
    templates: list[dict] = field(default_factory=list)
    reviews: dict[str, dict] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    def by_id(self) -> dict[str, Question]:
        return {question.id: question for question in self.questions}

    def of_topic(self, topic: str) -> list[Question]:
        """The questions of a topic, those a person wrote before the generated ones"""
        return sorted(
            (question for question in self.questions if question.topic == topic), key=lambda question: question.source != "curated"
        )


def plain(value: Any) -> Any:
    """YAML as plain data: dates as ISO text, so that a date value in a question is compared as the agent reads it"""
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def read_yaml(path: Path, issues: list[Issue]) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        issues.append(Issue("error", path.name, f"cannot be read: {str(exc).splitlines()[0] if str(exc) else exc}"))
        return {}
    if not isinstance(data, dict):
        issues.append(Issue("error", path.name, "must be a mapping at its top level"))
        return {}
    return plain(data)


def texts(value: Any) -> tuple[str, ...]:
    return tuple(value) if isinstance(value, list) and all(isinstance(item, str) for item in value) else ()


def parse_question(raw: Any, *, agent: str, topic: str, source: str, file: str, issues: list[Issue]) -> Question | None:
    """A question from its YAML, or None (with the issues said) if it cannot be one"""
    where = f"{file}:{raw.get('id', '?') if isinstance(raw, dict) else '?'}"
    if not isinstance(raw, dict):
        issues.append(Issue("error", where, "a question must be a mapping"))
        return None
    allowed = GENERATED_KEYS if source == "generated" else QUESTION_KEYS
    for key in sorted(set(raw) - allowed):
        issues.append(Issue("error", where, f"unknown key “{key}” (allowed: {', '.join(sorted(allowed))})"))
    for key in ("id", "text", "intent"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            issues.append(Issue("error", where, f"“{key}” is required and must be text"))
    if any(issue.where == where and issue.level == "error" for issue in issues):
        return None

    edges = []
    for item in raw.get("leads_to") or []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("why"), str) and item["why"].strip():
            edges.append(Edge(item["id"], item["why"].strip()))
        else:
            issues.append(Issue("error", where, "each leads_to entry needs an id and a why"))
    expected = raw.get("expected")
    check = raw.get("check") or ("auto" if expected is not None else "manual")
    return Question(
        id=raw["id"],
        agent=raw.get("agent", agent) if source == "generated" else agent,
        topic=raw.get("topic", topic) if source == "generated" else topic,
        text=" ".join(raw["text"].split()),
        intent=raw["intent"],
        support=raw.get("support", "supported"),
        interest=raw.get("interest", "medium"),
        audience=texts(raw.get("audience", [])),
        tags=texts(raw.get("tags", [])),
        requires=texts(raw.get("requires", [])),
        expected=expected if isinstance(expected, dict) else None,
        check=check,
        leads_to=tuple(edges),
        variants=texts(raw.get("variants", [])),
        status=raw.get("status", "draft"),
        reviewer=str(raw.get("reviewer", "") or ""),
        reviewed=str(raw.get("reviewed", "") or ""),
        notes=str(raw.get("notes", "") or "").strip(),
        source=source,
        file=file,
    )


def load_catalog(directory: Path = QUESTIONS_DIR) -> Catalog:
    """Every file of the catalog; whatever is wrong with them is in `issues` (see `validate` for the checks across files)"""
    catalog = Catalog()
    issues = catalog.issues
    for path in sorted(directory.glob("*.yaml")):
        data = read_yaml(path, issues)
        if path.name == CONCEPTS_FILE:
            catalog.concepts = data.get("concepts") or {}
            catalog.templates = data.get("templates") or []
        elif path.name == REVIEWS_FILE:
            catalog.reviews = data.get("reviews") or {}
        elif path.name == GENERATED_FILE:
            for raw in data.get("questions") or []:
                if question := parse_question(raw, agent="", topic="", source="generated", file=path.name, issues=issues):
                    catalog.questions.append(question)
        else:
            load_topic(catalog, path, data)
    for question in catalog.questions:
        if review := catalog.reviews.get(question.id):
            question.status = review.get("status", question.status)
            question.reviewer = str(review.get("reviewer", "") or "")
            question.reviewed = str(review.get("date", "") or "")
            question.notes = str(review.get("notes", "") or question.notes).strip()
    return catalog


def load_topic(catalog: Catalog, path: Path, data: dict) -> None:
    issues = catalog.issues
    for key in sorted(set(data) - TOPIC_KEYS):
        issues.append(Issue("error", path.name, f"unknown key “{key}” (allowed: {', '.join(sorted(TOPIC_KEYS))})"))
    topic, agent = data.get("topic"), data.get("agent")
    if not isinstance(topic, str) or not SLUG.match(topic):
        issues.append(Issue("error", path.name, "“topic” is required and must be lower case words joined by hyphens"))
        return
    if agent not in INTENTS_OF:
        issues.append(Issue("error", path.name, f"“agent” must be one of {', '.join(INTENTS_OF)}"))
        return
    if topic in catalog.topics:
        issues.append(Issue("error", path.name, f"topic “{topic}” is already in {catalog.topics[topic].file}"))
        return
    catalog.topics[topic] = Topic(topic, agent, str(data.get("title") or topic), str(data.get("summary") or "").strip(), path.name)
    for raw in data.get("questions") or []:
        if question := parse_question(raw, agent=agent, topic=topic, source="curated", file=path.name, issues=issues):
            catalog.questions.append(question)


@cache
def model_column_kinds() -> dict[str, str]:
    """The kind of each property column, as the inventory grid filters it: number, text, date or boolean"""
    from django.db import models

    from seed.models import PropertyState

    kinds = {}
    for item in PropertyState._meta.get_fields():
        if not getattr(item, "concrete", False) or item.is_relation:
            continue
        if isinstance(item, models.BooleanField):
            kinds[item.name] = "boolean"
        elif isinstance(item, models.DateField):  # a DateTimeField is a DateField too
            kinds[item.name] = "date"
        elif isinstance(item, models.CharField | models.TextField):
            kinds[item.name] = "text"
        elif isinstance(item, models.IntegerField | models.FloatField) or type(item).__name__ == "QuantityField":
            kinds[item.name] = "number"
    return kinds


def concept_kinds(catalog: Catalog) -> dict[str, str]:
    """The kind of the columns the catalog names, which may be an extra data column that the model does not have"""
    kinds = {}
    for item in catalog.concepts.get("columns") or []:
        if isinstance(item, dict) and isinstance(item.get("kind"), str):
            kinds[str(item.get("column") or item.get("id"))] = item["kind"]
    return kinds


def kind_of(name: str, catalog: Catalog) -> str | None:
    """The kind of a field in a question's expected plan, or None if it is not one the agent has"""
    if name == SEARCH_FIELD:
        return "search"
    if name == LABEL_FIELD:
        return "label"
    if name == ENERGY_USE or name in METRICS:
        return "metric"
    return concept_kinds(catalog).get(name) or model_column_kinds().get(name)


def is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def check_value(kind: str, name: str, op: str, item: dict, where: str, issues: list[Issue]) -> None:
    """The value a condition gives for an operator: its type, and whether it is there at all"""
    value = item.get("value")
    if op in NO_VALUE_OPS:
        if value is not None:
            issues.append(Issue("error", where, f"“{op}” takes no value"))
    elif op in PERCENT_OPS:
        if value is not None and not (is_number(value) and 0 < value <= 100):
            issues.append(Issue("error", where, "a percentage must be a number above 0 and up to 100"))
    elif op in LIST_OPS:
        if not (isinstance(value, list) and value and all(isinstance(entry, str) and entry for entry in value)):
            issues.append(Issue("error", where, f"“{op}” takes a list of text"))
    elif kind in ("number", "metric"):
        needed = [value, item.get("value_to")] if op == "between" else [value]
        if not all(is_number(entry) for entry in needed):
            issues.append(Issue("error", where, f"“{op}” on {name} needs {'two numbers' if op == 'between' else 'a number'}"))
    elif kind == "date":
        needed = [value, item.get("value_to")] if op == "between" else [value]
        if not all(isinstance(entry, str) and DATE.match(entry) for entry in needed):
            issues.append(Issue("error", where, "a date is YYYY-MM-DD text"))
    elif not (isinstance(value, str) and value):
        issues.append(Issue("error", where, f"“{op}” on {name} needs text"))


def check_condition(item: Any, where: str, catalog: Catalog, issues: list[Issue]) -> None:
    """A condition the agent should make of a question; `op` may be a list of operators that mean the same here"""
    if not isinstance(item, dict) or not isinstance(item.get("field"), str):
        issues.append(Issue("error", where, "each condition needs a field"))
        return
    allowed = {"field", "op", "value", "value_to", "months"}
    if extra := sorted(set(item) - allowed):
        issues.append(Issue("error", where, f"condition has unknown keys: {', '.join(extra)}"))
    name = item["field"]
    kind = kind_of(name, catalog)
    if kind is None:
        issues.append(Issue("error", where, f"“{name}” is not a field the agent has"))
        return
    ops = item.get("op") if isinstance(item.get("op"), list) else [item.get("op")]
    if not ops or any(op not in ALLOWED_OPS[kind] for op in ops):
        issues.append(Issue("error", where, f"“{item.get('op')}” cannot be used with {kind} field “{name}”"))
        return
    if name == ENERGY_USE:
        months = item.get("months")
        if not (isinstance(months, list) and months and all(isinstance(month, int) and 1 <= month <= 12 for month in months)):
            issues.append(Issue("error", where, "energy_use needs months, a list of numbers from 1 to 12"))
    elif "months" in item:
        issues.append(Issue("error", where, "months are only for energy_use"))
    for op in ops:
        check_value(kind, name, op, item, where, issues)


def check_plan(expected: dict, where: str, catalog: Catalog, issues: list[Issue]) -> None:
    """What the inventory agent should make of a question: conditions, a sort, or a report; or that it cannot be answered"""
    if extra := sorted(set(expected) - {"conditions", "sort", "report", "unsupported"}):
        issues.append(Issue("error", where, f"expected has unknown keys: {', '.join(extra)}"))
    if expected.get("unsupported") is True:
        if set(expected) != {"unsupported"}:
            issues.append(Issue("error", where, "an unsupported question expects nothing else"))
        return
    if "unsupported" in expected:
        issues.append(Issue("error", where, "unsupported must be true, or left out"))
    conditions, report = expected.get("conditions"), expected.get("report")
    if not conditions and not report:
        issues.append(Issue("error", where, "expected needs conditions, a report, or unsupported: true"))
    if conditions is not None and not isinstance(conditions, list):
        issues.append(Issue("error", where, "conditions must be a list"))
    for item in conditions if isinstance(conditions, list) else []:
        check_condition(item, where, catalog, issues)
    if report is not None:
        if not isinstance(report, dict) or report.get("kind") not in REPORT_KINDS:
            issues.append(Issue("error", where, f"a report is one of {', '.join(REPORT_KINDS)}"))
        elif kind_of(str(report.get("field")), catalog) != "text":
            issues.append(Issue("error", where, "a report is on a text field"))
    sort = expected.get("sort")
    if sort is not None and not (
        isinstance(sort, dict) and kind_of(str(sort.get("field")), catalog) and sort.get("direction") in ("asc", "desc")
    ):
        issues.append(Issue("error", where, "a sort needs a field the agent has and a direction, asc or desc"))


def check_chart(expected: dict, where: str, catalog: Catalog, issues: list[Issue]) -> None:
    """Which numeric columns a chart question is about"""
    fields = expected.get("fields")
    if set(expected) != {"fields"} or not (isinstance(fields, list) and 1 <= len(fields) <= 3):
        issues.append(Issue("error", where, "a chart expects fields: one to three numeric columns"))
        return
    for name in fields:
        if kind_of(str(name), catalog) != "number":
            issues.append(Issue("error", where, f"“{name}” is not a numeric column"))


def check_requires(question: Question, where: str, catalog: Catalog, issues: list[Issue]) -> None:
    for fact in question.requires:
        if fact in FACTS:
            continue
        match = COLUMN_FACT.match(fact)
        if not match:
            issues.append(
                Issue("error", where, f"unknown requirement “{fact}” (facts: {', '.join(FACTS)}; or column:<name>, extra:<name>)")
            )
        elif match.group(1) == "column" and kind_of(match.group(2), catalog) is None:
            issues.append(Issue("error", where, f"“{fact}” is not a property column (use extra: for an extra data column)"))


def validate(catalog: Catalog) -> list[Issue]:
    """Every problem in the catalog: what loading found, and what is wrong across questions (ids, links, plans, reviews)"""
    issues = list(catalog.issues)
    by_id: dict[str, Question] = {}
    texts_seen: dict[str, str] = {}
    for question in catalog.questions:
        where = f"{question.file}:{question.id}"
        if question.id in by_id:
            issues.append(Issue("error", where, f"id is already used in {by_id[question.id].file}"))
            continue
        by_id[question.id] = question
        validate_question(question, where, catalog, issues)
        key = re.sub(r"[^a-z0-9]+", " ", question.text.lower()).strip()
        if key in texts_seen:
            issues.append(Issue("warning", where, f"the same question as {texts_seen[key]}"))
        texts_seen.setdefault(key, question.id)

    for question in catalog.questions:
        where = f"{question.file}:{question.id}"
        for edge in question.leads_to:
            target = by_id.get(edge.id)
            if target is None:
                issues.append(Issue("error", where, f"leads_to “{edge.id}”, which is not a question"))
            elif target.id == question.id:
                issues.append(Issue("error", where, "leads_to itself"))
            elif target.agent != question.agent:
                issues.append(Issue("error", where, f"leads_to {edge.id}, a question of the {target.agent} agent"))
    linked = {edge.id for question in catalog.questions for edge in question.leads_to}
    for question in catalog.questions:
        if question.source == "curated" and question.support == "supported" and not question.leads_to and question.id not in linked:
            issues.append(Issue("warning", f"{question.file}:{question.id}", "is not linked to any other question"))

    for topic in catalog.topics.values():
        if not catalog.of_topic(topic.name):
            issues.append(Issue("warning", topic.file, f"topic “{topic.name}” has no questions"))
    for question in catalog.questions:
        if question.topic not in catalog.topics:
            issues.append(Issue("error", f"{question.file}:{question.id}", f"topic “{question.topic}” is not declared in a topic file"))
    for question_id, review in catalog.reviews.items():
        validate_review(question_id, review, by_id, issues)
    return issues


def validate_question(question: Question, where: str, catalog: Catalog, issues: list[Issue]) -> None:
    prefix = f"{PREFIX.get(question.agent, '?')}.{question.topic}."
    if not ID.match(question.id) or not question.id.startswith(prefix):
        issues.append(Issue("error", where, f"id must look like {prefix}<name> (lower case, digits, - _ .)"))
    if question.intent not in INTENTS_OF.get(question.agent, ()):
        issues.append(
            Issue("error", where, f"{question.agent} questions have an intent of {', '.join(INTENTS_OF.get(question.agent, ()))}")
        )
    for name, value, allowed in (
        ("support", question.support, SUPPORT),
        ("interest", question.interest, INTEREST),
        ("status", question.status, STATUSES),
        ("check", question.check, ("auto", "manual")),
    ):
        if value not in allowed:
            issues.append(Issue("error", where, f"{name} must be one of {', '.join(allowed)}"))
    if not MIN_TEXT_CHARS <= len(question.text) <= MAX_TEXT_CHARS:
        issues.append(Issue("error", where, f"text must be {MIN_TEXT_CHARS} to {MAX_TEXT_CHARS} characters"))
    for audience in question.audience:
        if audience not in AUDIENCES:
            issues.append(Issue("error", where, f"audience “{audience}” is not one of {', '.join(AUDIENCES)}"))
    for tag in question.tags:
        if not SLUG.match(tag):
            issues.append(Issue("error", where, f"tag “{tag}” must be lower case words joined by hyphens"))
    for variant in question.variants:
        if not MIN_TEXT_CHARS <= len(variant) <= MAX_TEXT_CHARS:
            issues.append(Issue("error", where, f"a variant must be {MIN_TEXT_CHARS} to {MAX_TEXT_CHARS} characters"))
    check_requires(question, where, catalog, issues)

    if question.support != "supported" and not question.notes:
        issues.append(Issue("error", where, f"a {question.support} question needs notes on what is missing"))
    if question.status != "draft" and question.source == "curated" and not question.reviewer:
        issues.append(Issue("error", where, f"a {question.status} question needs a reviewer"))
    if question.expected is None:
        if question.check == "auto":
            issues.append(Issue("error", where, "check: auto needs expected"))
        elif question.agent == "inventory" and question.support == "supported" and question.source == "curated" and not question.notes:
            issues.append(
                Issue("warning", where, "a supported inventory question should say what is expected, or in notes why it cannot be checked")
            )
        return
    if question.check == "manual":
        issues.append(Issue("error", where, "expected is given, so the question is checked: leave check out"))
    if question.intent == "benchmark":
        if question.expected != {"benchmark": True}:
            issues.append(Issue("error", where, "a benchmark question expects only benchmark: true"))
    elif question.intent in INTENTS_OF["inventory"]:
        check_plan(question.expected, where, catalog, issues)
    elif question.intent == "chart":
        check_chart(question.expected, where, catalog, issues)
    else:
        issues.append(Issue("error", where, f"a {question.intent} question cannot be checked by a test: leave expected out"))
    if question.expected.get("unsupported") is True and question.support == "supported":
        issues.append(Issue("error", where, "a question that cannot be answered is planned, not supported"))


def validate_review(question_id: str, review: Any, by_id: Mapping[str, Question], issues: list[Issue]) -> None:
    where = f"{REVIEWS_FILE}:{question_id}"
    if question_id not in by_id:
        issues.append(Issue("warning", where, "reviews a question that is not in the catalog (renamed or removed?)"))
        return
    if not isinstance(review, dict):
        issues.append(Issue("error", where, "a review must be a mapping"))
        return
    for key in sorted(set(review) - REVIEW_KEYS):
        issues.append(Issue("error", where, f"unknown key “{key}” (allowed: {', '.join(sorted(REVIEW_KEYS))})"))
    if review.get("status") not in STATUSES:
        issues.append(Issue("error", where, f"status must be one of {', '.join(STATUSES)}"))
    elif review["status"] != "draft" and not review.get("reviewer"):
        issues.append(Issue("error", where, "a decision needs a reviewer"))


def facts_of(organization) -> set[str]:
    """What is true of an organization that decides whether a question makes sense for it (see FACTS, and column:<name>)"""
    from seed.agent.columns import property_columns
    from seed.models import BuildingFile, Cycle, Element, InventoryDocument, Meter, PropertyMeasure, StatusLabel

    facts = set()
    checks = {
        "meters": Meter.objects.filter(property__organization=organization),
        "labels": StatusLabel.objects.filter(super_organization=organization.get_parent()),
        "documents": InventoryDocument.objects.filter(property__organization=organization),
        "elements": Element.objects.filter(property__organization=organization),
        "measures": PropertyMeasure.objects.filter(property_state__organization=organization.id),
        "building_files": BuildingFile.objects.filter(property_state__organization=organization.id),
    }
    facts.update(name for name, found in checks.items() if found.exists())
    if len(organization.access_level_names or []) > 1:
        facts.add("access_levels")
    if Cycle.objects.filter(organization=organization).count() >= 2:
        facts.add("cycles>=2")
    for column in property_columns(organization.id):
        if not column.get("related"):
            facts.add(f"{'extra' if column.get('is_extra_data') else 'column'}:{column['column_name']}")
    return facts


def unmet(question: Question, facts: Iterable[str]) -> list[str]:
    """What a question needs that an organization with these facts does not have"""
    have = set(facts)
    return [need for need in question.requires if need not in have]
