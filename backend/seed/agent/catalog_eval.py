"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Holds the agent to the catalog: each question that says what is `expected` is put to the agent's planner (the model that turns
a question into conditions, a sort or a report), and what the planner made of it is compared with what the catalog says. Only the
plan is checked, not the buildings it finds: this is about whether the agent understands the questions people would ask.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from seed.agent import benchmarks, charts
from seed.agent.catalog import Question, unmet
from seed.agent.metrics import ENERGY_USE, months_metric
from seed.agent.org_agent import Condition, Plan, PlanError

PASS, FAIL, SKIP = "pass", "fail", "skip"
SEARCH_OPS = {"mentions", "not_mentions"}
WHOLE_BOUNDS = {">": (">=", 1), ">=": (">=", 0), "<": ("<=", -1), "<=": ("<=", 0)}  # the inclusive bound, and how far to move the value


@dataclass(frozen=True)
class Outcome:
    id: str
    text: str
    state: str  # pass, fail or skip
    detail: str = ""


def expected_condition(item: dict) -> dict:
    """A condition of the catalog as a plan states it: energy use of some months is the metric for those months"""
    name = item["field"]
    if name == ENERGY_USE:
        name = months_metric(item["months"]).name
    return {"field": name, **{key: item[key] for key in ("op", "value", "value_to") if key in item}}


def planned_condition(condition: Condition) -> dict:
    target = condition.field
    if target.column:
        name = target.column["column_name"]
    elif target.metric:
        name = target.metric.name
    else:
        name = target.id
    value = [label for _, label in condition.value] if target.kind == "label" else condition.value
    planned = {"field": name, "op": condition.op}
    if value is not None:
        planned["value"] = value
    if condition.value_to is not None:
        planned["value_to"] = condition.value_to
    return planned


def same_value(expected: Any, planned: Any, *, any_of: bool = False) -> bool:
    """
    Whether the plan has the value the catalog expects: a number as that number, text alike, and for a list, the words among the
    plan's (or any one of them, when the words are alternatives to look for)
    """
    if isinstance(expected, int | float) and isinstance(planned, int | float):
        return math.isclose(expected, planned, rel_tol=1e-9)
    if isinstance(expected, list) and isinstance(planned, list):
        wanted, given = {str(item).casefold() for item in expected}, {str(item).casefold() for item in planned}
        return bool(wanted & given) if any_of else wanted <= given
    if isinstance(expected, str) and isinstance(planned, str):
        return expected.casefold() == planned.casefold()
    if isinstance(expected, str) and isinstance(planned, list):
        return expected.casefold() in {str(item).casefold() for item in planned}
    return False


def inclusive(op: str, value: Any) -> tuple[str, int] | None:
    """A bound on whole numbers as an inclusive one (over 2015 is from 2016), or None for anything else"""
    if op in WHOLE_BOUNDS and isinstance(value, int | float) and not isinstance(value, bool) and float(value).is_integer():
        return WHOLE_BOUNDS[op][0], int(value) + WHOLE_BOUNDS[op][1]
    return None


def matches(expected: dict, planned: dict) -> bool:
    if expected["field"] != planned["field"]:
        return False
    ops = expected["op"] if isinstance(expected["op"], list) else [expected["op"]]
    if "contains" in ops and isinstance(expected.get("value"), str):
        ops = [*ops, "contains_any"]  # a planner that lists the word among several still has the word
    any_of = planned["op"] in SEARCH_OPS
    if planned["op"] in ops and all(
        same_value(expected[key], planned.get(key), any_of=any_of) for key in ("value", "value_to") if key in expected
    ):
        return True
    # A year or a count has nothing between 2015 and 2016, so "after 2015" and "from 2016" ask the same
    return any(
        (bound := inclusive(op, expected.get("value"))) is not None and bound == inclusive(planned["op"], planned.get("value"))
        for op in ops
    )


def describe(condition: dict) -> str:
    op = "/".join(condition["op"]) if isinstance(condition["op"], list) else condition["op"]
    parts = [str(condition["field"]), str(op)]
    parts += [str(condition[key]) for key in ("value", "value_to") if key in condition]
    return " ".join(parts)


def differences(expected: dict, plan: Plan | None) -> list[str]:
    """What the plan does not make of a question that the catalog expects (nothing when it is right)"""
    if plan is None:  # the planner could not make a plan of it
        return [] if expected.get("unsupported") else ["the agent could not make a plan of it"]
    if expected.get("unsupported"):
        found = plan.conditions or plan.report
        return ["the agent made a plan of it, but the catalog says it cannot be answered"] if found and not plan.unsupported else []

    problems = []
    wanted = [expected_condition(item) for item in expected.get("conditions") or []]
    planned = [planned_condition(item) for item in plan.conditions]
    for condition in wanted:
        found = next((item for item in planned if matches(condition, item)), None)
        if found is None:
            problems.append(f"missing {describe(condition)}")
        else:
            planned.remove(found)
    problems += [f"extra {describe(item)}" for item in planned]
    if plan.unsupported:
        problems.append(f"left out: {plan.unsupported}")

    if sort := expected.get("sort"):
        got = (plan.sort[0].column.get("column_name") or plan.sort[0].id, plan.sort[1]) if plan.sort and plan.sort[0].column else None
        if got != (sort["field"], sort["direction"]):
            problems.append(f"sort should be {sort['field']} {sort['direction']}, not {got}")
    if report := expected.get("report"):
        got_report = plan.report
        if got_report is None:
            problems.append("no report")
        else:
            level = got_report.level.casefold() if got_report.level else None
            wanted_level = report.get("level").casefold() if report.get("level") else None
            if (got_report.kind, got_report.column.get("column_name"), level) != (report["kind"], report["field"], wanted_level):
                problems.append(f"report should be {report['kind']} of {report['field']} at {wanted_level or 'every level'}")
    elif plan.report:
        problems.append("a report that the catalog does not expect")
    return problems


def check_chart(question: Question, chart_columns: list[dict]) -> list[str]:
    """What a chart question needs of the agent that needs no model: to be seen as one, and to name the columns it is about"""
    if charts.chart_intent(question.text) is None:
        return ["the agent does not see it as a request for a chart"]
    named = {item["column_name"] for item in charts.mentioned_fields(question.text, chart_columns)}
    missing = [name for name in (question.expected or {}).get("fields", []) if name not in named]
    return [f"does not name {', '.join(missing)}, which the agent has to be told"] if missing else []


def check_benchmark(text: str) -> list[str]:
    """What a benchmark question needs of the agent that needs no model: to be seen as one, so that SEED answers it from the data"""
    if not benchmarks.benchmark_intent(text):
        return ["the agent does not see it as a request to place buildings among benchmark distributions"]
    return []


def evaluate(
    questions: Iterable[Question],
    planner: Callable[[str], Plan],
    *,
    facts: Iterable[str] | None = None,
    chart_columns: list[dict] | None = None,
    include_planned: bool = False,
    include_variants: bool = True,
) -> list[Outcome]:
    """
    An outcome for each question that is checked (and each of its variants), or skipped with the reason: it needs what the
    organization does not have, it is only planned, or nothing says what to expect. `planner` makes a plan of the text of a
    question, or raises PlanError when it cannot.
    """
    outcomes = []
    for question in questions:
        texts = [(question.id, question.text), *((f"{question.id}~{number}", text) for number, text in enumerate(question.variants, 1))]
        if question.check != "auto" or question.expected is None:
            outcomes.append(Outcome(question.id, question.text, SKIP, "nothing says what to expect"))
            continue
        if question.support == "planned" and not include_planned:
            outcomes.append(Outcome(question.id, question.text, SKIP, "planned, not supported yet"))
            continue
        if facts is not None and (missing := unmet(question, facts)):
            outcomes.append(Outcome(question.id, question.text, SKIP, f"the organization lacks {', '.join(missing)}"))
            continue
        for identifier, text in texts if include_variants else texts[:1]:
            if question.intent == "chart":
                problems = check_chart(question, chart_columns or [])
            elif question.intent == "benchmark":
                problems = check_benchmark(text)
            else:
                try:
                    plan = planner(text)
                except PlanError:
                    plan = None
                problems = differences(question.expected, plan)
            outcomes.append(Outcome(identifier, text, FAIL if problems else PASS, "; ".join(problems)))
    return outcomes


def summarize(outcomes: Iterable[Outcome]) -> dict[str, int]:
    counts = {PASS: 0, FAIL: 0, SKIP: 0}
    for outcome in outcomes:
        counts[outcome.state] += 1
    return counts
