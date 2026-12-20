"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The map of questions the SEED Agent is built and tested against (see `catalog`), as an organization's owner sees it: the questions
about the whole portfolio (the inventory agent), and the questions about one building (the property agent), by topic, with what
each one needs of the organization's data, which of them that data supports, and the questions each leads on to. Nothing here
is read by the agent when it answers.
"""

from collections.abc import Iterable, Mapping
from functools import cache

from seed.agent.catalog import FACTS, INTENTS_OF, Catalog, Question, facts_of, load_catalog, unmet

AVAILABLE = "available"  # the agent can answer it, and the organization has the data it needs
NEEDS_DATA = "needs_data"  # the agent can answer it, but the organization lacks something it needs
PLANNED = "planned"  # wanted, and not built yet
STATES = (AVAILABLE, NEEDS_DATA, PLANNED)
HIDDEN_STATUS = "rejected"  # a reviewer decided that the agent should not take it on


@cache
def shipped_catalog() -> Catalog:
    """The catalog that comes with SEED, read once: it is only read, and changes with a release"""
    return load_catalog()


def state_of(question: Question, facts: set[str]) -> str:
    if question.support == "planned":
        return PLANNED
    return NEEDS_DATA if unmet(question, facts) else AVAILABLE


def counts_of(items: Iterable[Mapping]) -> dict[str, int]:
    """How many questions there are, and how many of each state"""
    states = [item["state"] for item in items]
    return {"questions": len(states), **{state: states.count(state) for state in STATES}}


def describe(question: Question, facts: set[str], shown: Mapping[str, Question]) -> dict:
    """A question as the owner sees it: not what reviewers wrote (who, and when), but the notes that tell of a caveat"""
    state = state_of(question, facts)
    return {
        "id": question.id,
        "text": question.text,
        "intent": question.intent,
        "support": question.support,
        "interest": question.interest,
        "source": question.source,
        "state": state,
        "requires": list(question.requires),
        "missing": [] if state == PLANNED else unmet(question, facts),
        "notes": question.notes if question.support != "supported" else "",
        "leads_to": [{"id": edge.id, "text": shown[edge.id].text, "why": edge.why} for edge in question.leads_to if edge.id in shown],
    }


def question_map(organization, catalog: Catalog | None = None) -> dict:
    """
    What the organization has the data for among the catalog's questions, by scope (the agent that answers: the inventory agent
    for the portfolio, the property agent for one building) and topic. Questions that a reviewer rejected are left out.
    """
    catalog = catalog or shipped_catalog()
    facts = facts_of(organization)
    shown = {question.id: question for question in catalog.questions if question.status != HIDDEN_STATUS}
    scopes = []
    for agent in INTENTS_OF:
        topics, in_scope = [], []
        for topic in (item for item in catalog.topics.values() if item.agent == agent):
            questions = [describe(question, facts, shown) for question in catalog.of_topic(topic.name) if question.id in shown]
            if questions:
                in_scope.extend(questions)
                topics.append(
                    {
                        "id": topic.name,
                        "title": topic.title,
                        "summary": topic.summary,
                        "counts": counts_of(questions),
                        "questions": questions,
                    }
                )
        scopes.append({"agent": agent, "counts": counts_of(in_scope), "topics": topics})
    return {"data": [{"fact": fact, "has": fact in facts} for fact in FACTS], "scopes": scopes}
