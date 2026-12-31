"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What a person needs to review the catalog: a sheet of every question by topic, a spreadsheet to fill in (and the way to bring
the decisions back into `reviews.yaml`), and a map of how the questions lead on to each other.
"""

import csv
import io
import re
from collections import Counter

import yaml

from seed.agent.catalog import INTENTS_OF, REVIEW_KEYS, STATUSES, Catalog, Issue, Question

CSV_COLUMNS = (
    "id",
    "agent",
    "topic",
    "source",
    "intent",
    "support",
    "interest",
    "status",
    "reviewer",
    "reviewed",
    "question",
    "requires",
    "expected",
    "leads_to",
    "notes",
)
REVIEW_COLUMNS = ("status", "reviewer", "reviewed", "notes")
REVIEWS_HEADER = """\
# What people decided about each question: status (draft, approved, needs-work or rejected), who decided and when, and why.
# Edit by hand, or fill in the spreadsheet from `manage.py agent_questions report` and bring it back with
# `manage.py agent_questions review --from-csv <file>`. Generating questions never changes this file.
"""
MAP_TEXT_CHARS = 56


def describe_expected(expected: dict | None) -> str:
    """What the agent should make of a question, in a line"""
    if not expected:
        return ""
    if expected.get("unsupported"):
        return "cannot be answered yet"
    if "fields" in expected:
        return "chart of " + ", ".join(expected["fields"])
    if expected.get("benchmark"):
        return "placed among the benchmark distributions"
    parts = []
    for item in expected.get("conditions") or []:
        shown = {**item, "op": "/".join(item["op"]) if isinstance(item["op"], list) else item["op"]}
        months = f" in {item['months']}" if "months" in item else ""
        parts.append(" ".join(str(shown[key]) for key in ("field", "op", "value", "value_to") if key in shown) + months)
    text = " AND ".join(parts)
    if report := expected.get("report"):
        part = f"{report['kind']} of {report['field']} at {report.get('level') or 'every level'}"
        text = f"{text}; {part}" if text else part
    if sort := expected.get("sort"):
        text += f"; sort by {sort['field']} {sort['direction']}"
    return text


def counts_by_topic(catalog: Catalog) -> list[dict]:
    rows = []
    for topic in catalog.topics.values():
        questions = catalog.of_topic(topic.name)
        status, support = Counter(q.status for q in questions), Counter(q.support for q in questions)
        rows.append({"topic": topic, "total": len(questions), "status": status, "support": support})
    return rows


def cell(text: str) -> str:
    """Text for a Markdown table cell"""
    return text.replace("|", "\\|").replace("\n", " ")


def render_review(catalog: Catalog, issues: list[Issue] | None = None) -> str:
    """The sheet to read: a summary, then every topic with each of its questions"""
    lines = ["# SEED Agent question catalog: review sheet", ""]
    total = Counter(question.status for question in catalog.questions)
    lines += [
        f"{len(catalog.questions)} questions in {len(catalog.topics)} topics: "
        + ", ".join(f"{total.get(status, 0)} {status}" for status in STATUSES)
        + ".",
        "",
        (
            "Review by changing `status` in `reviews.yaml`, or in the spreadsheet next to this sheet. A question is only as good as its "
            "`expected`, which tests hold the agent to."
        ),
        "",
    ]
    if issues:
        errors = sum(issue.level == "error" for issue in issues)
        lines += [f"**{errors} errors and {len(issues) - errors} warnings** in the catalog files (see `agent_questions validate`).", ""]
    lines += ["## Summary", "", "| Agent | Topic | Questions | " + " | ".join(STATUSES) + " | supported | partial | planned |"]
    lines.append("|---|---|---:|" + "---:|" * (len(STATUSES) + 3))
    for row in counts_by_topic(catalog):
        topic, status, support = row["topic"], row["status"], row["support"]
        lines.append(
            f"| {topic.agent} | [{topic.name}](#{topic.agent}-{topic.name}) | {row['total']} | "
            + " | ".join(str(status.get(name, 0)) for name in STATUSES)
            + " | "
            + " | ".join(str(support.get(name, 0)) for name in ("supported", "partial", "planned"))
            + " |"
        )
    for agent in INTENTS_OF:
        lines += ["", f"## {agent.capitalize()} agent"]
        for topic in (item for item in catalog.topics.values() if item.agent == agent):
            lines += ["", f"### {agent} {topic.name}: {topic.title}", ""]
            if topic.summary:
                lines += [topic.summary, ""]
            lines += [
                "| Status | Id | Question | Intent | Interest | Support | Needs | Expected | Next | Notes |",
                "|---|---|---|---|---|---|---|---|---:|---|",
            ]
            for question in catalog.of_topic(topic.name):
                lines.append(
                    f"| {question.status} | `{question.id}` | {cell(question.text)} | {question.intent} | {question.interest} | "
                    f"{question.support} | {cell(', '.join(question.requires))} | {cell(describe_expected(question.expected))} | "
                    f"{len(question.leads_to) or ''} | {cell(question.notes)} |"
                )
    return "\n".join(lines) + "\n"


def csv_row(question: Question) -> dict:
    return {
        "id": question.id,
        "agent": question.agent,
        "topic": question.topic,
        "source": question.source,
        "intent": question.intent,
        "support": question.support,
        "interest": question.interest,
        "status": question.status,
        "reviewer": question.reviewer,
        "reviewed": question.reviewed,
        "question": question.text,
        "requires": ", ".join(question.requires),
        "expected": describe_expected(question.expected),
        "leads_to": ", ".join(edge.id for edge in question.leads_to),
        "notes": question.notes,
    }


def render_csv(catalog: Catalog) -> str:
    """A spreadsheet of every question, whose status, reviewer, reviewed and notes columns are for people to fill in"""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(csv_row(question) for question in catalog.questions)
    return out.getvalue()


def node_name(question_id: str) -> str:
    return "q_" + re.sub(r"[^A-Za-z0-9]", "_", question_id)


def node_label(question: Question) -> str:
    text = question.text if len(question.text) <= MAP_TEXT_CHARS else question.text[: MAP_TEXT_CHARS - 1].rstrip() + "…"
    return text.replace('"', "'")


def render_map(catalog: Catalog) -> str:
    """Mermaid diagrams: how the topics lead on to each other, and then each topic's questions and the links between them"""
    by_id = catalog.by_id()
    lines = ["# SEED Agent question map", "", "How the questions lead on to each other. Open this in a viewer that draws Mermaid.", ""]
    between: Counter = Counter()
    for question in catalog.questions:
        for edge in question.leads_to:
            if (target := by_id.get(edge.id)) and target.topic != question.topic:
                between[(question.topic, target.topic)] += 1
    lines += ["## Topics", "", "```mermaid", "flowchart LR"]
    for topic in catalog.topics.values():
        lines.append(f'  t_{re.sub(r"[^A-Za-z0-9]", "_", topic.name)}["{topic.name}<br/>{len(catalog.of_topic(topic.name))} questions"]')
    for (source, target), number in sorted(between.items()):
        lines.append(f"  t_{re.sub(r'[^A-Za-z0-9]', '_', source)} -->|{number}| t_{re.sub(r'[^A-Za-z0-9]', '_', target)}")
    lines += ["```", ""]

    for topic in catalog.topics.values():
        curated = [question for question in catalog.of_topic(topic.name) if question.source == "curated"]
        if not curated:
            continue
        lines += [f"## {topic.agent} {topic.name}", "", f"{topic.title}", "", "```mermaid", "flowchart TD"]
        shown = {question.id for question in curated}
        outside = []
        for question in curated:
            lines.append(f'  {node_name(question.id)}["{node_label(question)}"]')
            for edge in question.leads_to:
                if (target := by_id.get(edge.id)) and target.id not in shown and target not in outside:
                    outside.append(target)
        for target in outside:
            lines.append(f'  {node_name(target.id)}(["{target.topic}: {node_label(target)}"])')
        for question in curated:
            lines += [f"  {node_name(question.id)} --> {node_name(edge.id)}" for edge in question.leads_to if edge.id in by_id]
        planned = [node_name(question.id) for question in curated if question.support != "supported"]
        lines.append("  classDef planned stroke-dasharray: 4 3")
        if planned:
            lines.append(f"  class {','.join(planned)} planned")
        lines += ["```", ""]
    return "\n".join(lines)


def render_reviews(reviews: dict[str, dict]) -> str:
    """The text of reviews.yaml"""
    body = yaml.safe_dump(
        {"reviews": dict(sorted(reviews.items()))}, sort_keys=False, allow_unicode=True, width=140, default_flow_style=None
    )
    return REVIEWS_HEADER + body


def apply_review_csv(catalog: Catalog, text: str) -> tuple[dict[str, dict], list[Issue]]:
    """
    The reviews with the decisions of a filled-in spreadsheet: a row whose status, reviewer, reviewed or notes differ from what the
    catalog has, for a question that is in it, replaces that question's review. Returns the reviews and what was wrong.
    """
    issues: list[Issue] = []
    reviews = {key: dict(value) for key, value in catalog.reviews.items()}
    by_id = catalog.by_id()
    reader = csv.DictReader(io.StringIO(text))
    if not {"id", *REVIEW_COLUMNS} <= set(reader.fieldnames or []):
        return reviews, [Issue("error", "csv", f"the spreadsheet needs the columns id, {', '.join(REVIEW_COLUMNS)}")]
    for number, row in enumerate(reader, 2):
        question = by_id.get((row.get("id") or "").strip())
        where = f"csv row {number}"
        if question is None:
            issues.append(Issue("error", where, f"“{row.get('id')}” is not a question in the catalog"))
            continue
        status = (row.get("status") or "").strip() or question.status
        if status not in STATUSES:
            issues.append(Issue("error", where, f"status “{status}” must be one of {', '.join(STATUSES)}"))
            continue
        decided = {
            "status": status,
            "reviewer": (row.get("reviewer") or "").strip(),
            "date": (row.get("reviewed") or "").strip(),
            "notes": (row.get("notes") or "").strip(),
        }
        if decided == {"status": question.status, "reviewer": question.reviewer, "date": question.reviewed, "notes": question.notes}:
            continue
        if status != "draft" and not decided["reviewer"]:
            issues.append(Issue("error", where, f"{question.id}: a {status} question needs a reviewer"))
            continue
        reviews[question.id] = {key: value for key, value in decided.items() if value and key in REVIEW_KEYS}
    return reviews, issues
