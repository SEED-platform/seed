"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Draft questions made from the catalog's concepts (columns, search terms, seasons) and templates (the ways to ask about each
kind of concept), so that the catalog covers the agent's abilities without anyone typing each question. Generating is
deterministic: the same files make the same drafts, in the same order, so `generated.yaml` can be checked in and compared. Every
draft is a draft until a person reviews it in `reviews.yaml`; curated questions of the same text win over a generated one.
"""

import re
from collections.abc import Iterator
from typing import Any

import yaml

from seed.agent.catalog import CONCEPTS_FILE, PREFIX, Catalog, Issue
from seed.agent.metrics import METRICS

GENERATED_HEADER = """\
# Draft questions made from concepts.yaml by `manage.py agent_questions generate`. Do not edit: change concepts.yaml, then
# generate again. Decisions about these questions go in reviews.yaml, which generating never touches.
"""
EACH = ("values", "low", "ranges", "examples", "contains", "prefixes", "once")
TEMPLATE_KEYS = {
    "id",
    "for",
    "kind",
    "each",
    "when",
    "agent",
    "topic",
    "intent",
    "interest",
    "audience",
    "tags",
    "requires",
    "text",
    "expected",
}
OUTPUT_KEYS = ("id", "agent", "topic", "text", "intent", "interest", "audience", "tags", "requires", "expected")


def slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-") or "x"


def fill(value: Any, context: dict) -> Any:
    """The template's value with its {names} filled in; a value that is only a {name} keeps the type of what fills it"""
    if isinstance(value, str):
        whole = re.fullmatch(r"\{(\w+)\}", value)
        return context[whole.group(1)] if whole else value.format_map(context)
    if isinstance(value, dict):
        return {key: fill(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, context) for item in value]
    return value


def concepts_for(catalog: Catalog, kind: str) -> list[dict]:
    """The concepts a template is for: the columns, the search terms, or the seasons (from the metrics, so they cannot drift)"""
    if kind == "seasons":
        return [
            {"id": metric.name, "label": metric.short.lower(), "span": metric.span, "topic": "energy-use", "flags": []}
            for metric in METRICS.values()
        ]
    items = catalog.concepts.get(kind) or []
    return [item for item in items if isinstance(item, dict) and item.get("id")]


def iterations(template: dict, concept: dict) -> Iterator[tuple[str, dict]]:
    """(the end of the id, what the template's {names} get) for each way the concept is used by the template"""
    each = template.get("each", "once")
    if each == "once":
        yield "", {}
    elif each == "ranges":
        for low, high in concept.get("ranges") or []:
            yield f"-{slug(low)}-{slug(high)}", {"low": low, "high": high}
    else:
        key = "value" if each in ("values", "low") else "example"  # the name the template uses
        for value in concept.get(each) or []:
            yield f"-{slug(value)}", {key: value}


def generate(catalog: Catalog) -> tuple[list[dict], list[Issue]]:
    """The drafts, and what is wrong with the templates"""
    issues: list[Issue] = []
    taken = {re.sub(r"[^a-z0-9]+", " ", question.text.lower()).strip() for question in catalog.questions if question.source == "curated"}
    drafts: list[dict] = []
    for template in catalog.templates:
        where = f"{CONCEPTS_FILE}:{template.get('id', '?') if isinstance(template, dict) else '?'}"
        if not isinstance(template, dict) or not all(isinstance(template.get(key), str) for key in ("id", "for", "text", "intent")):
            issues.append(Issue("error", where, "a template needs an id, for, intent and text"))
            continue
        if extra := sorted(set(template) - TEMPLATE_KEYS):
            issues.append(Issue("error", where, f"unknown keys: {', '.join(extra)}"))
        if template.get("each", "once") not in EACH:
            issues.append(Issue("error", where, f"each must be one of {', '.join(EACH)}"))
            continue
        agent = template.get("agent", "inventory")
        for concept in concepts_for(catalog, template["for"]):
            if template.get("kind") and concept.get("kind") != template["kind"]:
                continue
            if template.get("when") and template["when"] not in (concept.get("flags") or []):
                continue
            if concept.get("templates") and template["id"] not in concept["templates"]:
                continue  # a concept can say which templates fit it, such as a year, which is never "over 1980"
            topic = template.get("topic") or concept.get("topic")
            for ending, extra_context in iterations(template, concept):
                context = {
                    "column": concept.get("column") or concept["id"],
                    "unit": concept.get("unit", ""),
                    **{key: value for key, value in concept.items() if key not in ("column", "unit")},
                    **extra_context,
                }
                try:
                    text = fill(template["text"], context)
                    expected = fill(template["expected"], context) if "expected" in template else None
                    requires = fill(template.get("requires", []), context)
                except (KeyError, IndexError, ValueError) as exc:
                    issues.append(Issue("error", where, f"cannot fill {concept['id']}: {exc!r}"))
                    continue
                if re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() in taken:
                    continue
                draft = {
                    "id": f"{PREFIX.get(agent, agent)}.{topic}.gen-{template['id']}-{slug(concept['id'])}{ending}",
                    "agent": agent,
                    "topic": topic,
                    "text": text,
                    "intent": template["intent"],
                    "interest": template.get("interest", "medium"),
                    "audience": template.get("audience", []),
                    "tags": template.get("tags", []),
                    "requires": requires,
                    "expected": expected,
                }
                drafts.append({key: draft[key] for key in OUTPUT_KEYS if draft[key] not in (None, [], "")})
    return drafts, issues


class PlainDumper(yaml.SafeDumper):
    """Writes every value out in full: a reviewer reads one draft at a time, so shared lists must not become anchors and aliases"""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def render_generated(drafts: list[dict]) -> str:
    """The text of generated.yaml for the drafts"""
    body = yaml.dump({"questions": drafts}, Dumper=PlainDumper, sort_keys=False, allow_unicode=True, width=140, default_flow_style=None)
    return GENERATED_HEADER + body
