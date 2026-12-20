# SEED Agent question catalog

A reviewable map of the questions the in-app SEED Agent can answer, and the ones people would like it to. It is a small
expert system: each question is a node with what it asks, what kind of answer it needs, what must be true of an organization
for it to make sense, what the agent should make of it, and which questions it leads on to. People review it; tests and an
evaluation command hold the agent to it. Nothing here is read by the agent at run time. Organization owners see it, for their
organization's data, on the **Agent Documents** page (questions about the portfolio, and about one building, by topic).

Run every command from `backend/`:

```sh
uv run python manage.py agent_questions --settings=config.settings.dev <command>
```

## The files

| File                   | What it is                                                                                      | Who edits it           |
| ---------------------- | ----------------------------------------------------------------------------------------------- | ---------------------- |
| `<agent>-<topic>.yaml` | A topic of the map and its curated questions, such as `inventory-systems.yaml`                  | Authors, by hand       |
| `concepts.yaml`        | Vocabulary (columns, equipment terms) and templates that turn it into draft questions           | Authors, by hand       |
| `generated.yaml`       | Drafts made from `concepts.yaml`. Never edit; make it again with `generate`                     | `generate`             |
| `reviews.yaml`         | What reviewers decided about each question. Generating never touches it, so no decision is lost | Reviewers, or `review` |

The inventory agent finds buildings in an organization's inventory (intents `filter`, `search`, `report`). The property agent
answers about one building (intents `record`, `documents`, `chart`, `advice`, `reference`). Both place buildings among the
ENERGY STAR Data Explorer distributions of their property types (intent `benchmark`). Ids are
`inv.<topic>.<name>` or `prop.<topic>.<name>`.

## A question

```yaml
- id: inv.benchmarking.high-eui-large
  text: Which buildings larger than 100,000 sqft have site EUI over 100?
  intent: filter # what kind of answer it needs
  support: supported # supported, partial, or planned (wanted, not built)
  interest: high # high, medium or low: how likely someone is to ask it
  audience: [analyst, program-manager]
  tags: [eui, size]
  requires: ['column:site_eui', meters] # what an organization needs for it to make sense
  variants: ['Big buildings that use a lot of energy per square foot'] # other ways to ask it
  notes: Why it is here, or what is missing (a planned or partial question needs notes)
  expected: # what the agent should make of it (see below)
    conditions:
      - { field: gross_floor_area, op: '>', value: 100000 }
      - { field: site_eui, op: '>', value: 100 }
  leads_to: # questions a person might ask next, and why
    - {
        id: inv.systems.high-eui-boilers,
        why: Look for equipment that explains high use,
      }
```

`requires` are facts about an organization: `meters`, `labels`, `access_levels`, `documents`, `elements`, `measures`,
`building_files`, `cycles>=2`, `column:<name>` (a property column) or `extra:<name>` (an extra data column). The evaluation
skips questions an organization does not meet.

`expected` is what makes a question testable. Leave it out and the question is checked by a person only (the review sheet says
so; say why in `notes`). It has the shape of the agent's plan:

- `conditions`: `field`, `op`, `value` (and `value_to` for `between`; `months` for `energy_use`). `op` may be a list of
  operators that mean the same here (`[contains, '=']`). Fields are column names, or `search` (words found in the building's
  records), `labels`, `energy_use`, or a season such as `summer_energy`.
- `sort`: `{field, direction}`; `report`: `{kind: breakdown|inconsistencies, field, level}` for a report over access levels.
- `unsupported: true` for a planned question: the agent should say it cannot answer it.
- For a `chart` question: `fields: [column, ...]`, the columns it should plot.
- For a `benchmark` question: `benchmark: true`, which holds the agent to seeing it as one (SEED answers it from the data, with no model).

When the evaluation compares a plan with `expected`, text ignores case; a text value may be one of the words the agent
lists; a search (`mentions`, `not_mentions`) needs any one of the listed words, so list the words that stand for the idea
(including the phrase as the question says it); other lists need every word; and a bound on whole numbers reads the same
either side of the step (`> 2015` and `>= 2016`). Every other difference is a finding.

A vague word ("large", "worst") is expected to be a percentage of the inventory (`top_percent` with no `value`), because the
agent says which reading it used and a reviewer decides whether it is the right default.

## Workflow

1. **Check**: `validate` (add `--strict` to fail on warnings). It checks keys, ids, links, plans, requirements, reviews, and
   that the templates fill.
2. **Add**: edit a topic file, or add a concept or template to `concepts.yaml` (a column with its values makes a family of
   threshold, range, percentile and completeness questions). Then `generate`; `generate --check` says whether
   `generated.yaml` is current (a test fails if it is not).
3. **Review**: `report` writes `review.md` (read it by topic), `review.csv` (a spreadsheet to fill in) and `map.md` (the topics
   and how questions lead on, as Mermaid) to `.build/agent-questions`.
   - Fill in `status` (`draft`, `approved`, `needs-work`, `rejected`), `reviewer`, `reviewed` (a date) and `notes` in the
     spreadsheet, then `review --from-csv review.csv`. Or decide in the terminal:
     `review --status approved --reviewer "Ann" --topic compliance` (or `--id <id>`, repeatable).
   - A decision needs a reviewer. Questions stay `draft` until someone decides.
4. **Evaluate**: `eval --org <id>` puts each question and its variants to the real planner (the model configured for the
   agent, with `SEED_AGENT_ENABLED=true`) with that organization's columns, labels and access levels, and compares what it makes of
   them with `expected`. It needs a model, so CI does not run it. Narrow it with `--source curated`, `--topic`, `--id`,
   `--status approved`, `--limit`, or `--no-variants`; `--json` keeps the outcomes. A failure is a finding: either the agent
   misreads the question, or `expected` is wrong. Decide which.

The shipped catalog and the commands are held by `seed/tests/test_agent_catalog.py`, which needs no model.

## Writing good questions

- Write them as a person would ask them, not as the agent prefers. Put other wordings in `variants`.
- Use the names SEED gives columns (`site EUI`, `ENERGY STAR score`), so people's words and the agent's agree.
- Say what is wrong when it is not `supported`: a planned question is a backlog item, and its notes say what is missing.
- Link what a person would ask next. A question nobody leads to or from is a warning, because the map is the point.
