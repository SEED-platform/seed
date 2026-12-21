"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from seed.agent import catalog, catalog_eval, catalog_generate, catalog_report, charts, reports
from seed.agent.catalog import QUESTIONS_DIR, STATUSES, Catalog, Question

DEFAULT_OUT = Path(".build/agent-questions")


class Command(BaseCommand):
    help = (
        "Work with the catalog of questions the SEED Agent can answer (seed/agent/questions): check it, make its draft questions, "
        "make the sheets to review it by, record decisions, and hold the agent's planner to it."
    )

    def add_arguments(self, parser):
        parser.add_argument("--directory", type=Path, default=QUESTIONS_DIR, help="The catalog's directory (default: seed/agent/questions)")
        actions = parser.add_subparsers(dest="action", required=True)

        check = actions.add_parser("validate", help="Check the files: keys, ids, links, plans, requirements, reviews")
        check.add_argument("--strict", action="store_true", help="Fail on warnings too")

        make = actions.add_parser("generate", help="Make generated.yaml from the concepts and templates in concepts.yaml")
        make.add_argument("--check", action="store_true", help="Only say whether generated.yaml is up to date")

        sheets = actions.add_parser("report", help="Write the review sheet, the spreadsheet and the map")
        sheets.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"Where to write them (default: {DEFAULT_OUT})")

        review = actions.add_parser("review", help="Record decisions in reviews.yaml, from a filled-in spreadsheet or for chosen questions")
        review.add_argument(
            "--from-csv", type=Path, help="A spreadsheet made by `report`, with the status, reviewer, reviewed and notes filled in"
        )
        review.add_argument("--status", choices=STATUSES, help="The decision for the chosen questions")
        review.add_argument("--reviewer", help="Who decided")
        review.add_argument("--notes", default="", help="Why")
        review.add_argument("--id", action="append", dest="ids", help="A question (repeatable)")
        review.add_argument("--topic", action="append", dest="topics", help="Every question of a topic (repeatable)")

        run = actions.add_parser("eval", help="Put the questions to the agent's planner and compare what it makes of them with the catalog")
        run.add_argument(
            "--org", type=int, required=True, help="The organization whose columns, access levels and labels the planner is given"
        )
        run.add_argument("--id", action="append", dest="ids", help="Only this question (repeatable)")
        run.add_argument("--topic", action="append", dest="topics", help="Only this topic (repeatable)")
        run.add_argument("--status", choices=STATUSES, help="Only questions with this review status")
        run.add_argument("--source", choices=("curated", "generated"), help="Only questions written by a person, or only generated ones")
        run.add_argument("--limit", type=int, help="At most this many questions, to try it out")
        run.add_argument(
            "--include-planned", action="store_true", help="Also put the planned questions, which should not be understood yet"
        )
        run.add_argument("--no-variants", action="store_true", help="Only the question, not its other wordings")
        run.add_argument("--json", type=Path, dest="json_out", help="Also write the outcomes here")

    def handle(self, *args, action, directory, **options):
        loaded = catalog.load_catalog(directory)
        getattr(self, f"_{action}")(loaded, directory=directory, **options)

    def _validate(self, loaded: Catalog, *, strict=False, **options):
        issues = self._issues(loaded)
        errors = sum(issue.level == "error" for issue in issues)
        warnings = len(issues) - errors
        self.stdout.write(f"{len(loaded.questions)} questions in {len(loaded.topics)} topics: {errors} errors, {warnings} warnings.")
        if errors or (strict and warnings):
            raise CommandError("The catalog has problems.")

    def _issues(self, loaded: Catalog) -> list[catalog.Issue]:
        issues = catalog.validate(loaded)
        _, generating = catalog_generate.generate(loaded)
        issues += generating
        for issue in issues:
            self.stdout.write(str(issue))
        return issues

    def _generate(self, loaded: Catalog, *, directory: Path, check=False, **options):
        drafts, issues = catalog_generate.generate(loaded)
        for issue in issues:
            self.stdout.write(str(issue))
        if any(issue.level == "error" for issue in issues):
            raise CommandError("The templates have problems.")
        text = catalog_generate.render_generated(drafts)
        path = directory / catalog.GENERATED_FILE
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                raise CommandError(f"{path.name} is not up to date: run `manage.py agent_questions generate`.")
            self.stdout.write(f"{path.name} is up to date ({len(drafts)} drafts).")
            return
        path.write_text(text, encoding="utf-8")
        self.stdout.write(f"Wrote {len(drafts)} drafts to {path}.")

    def _report(self, loaded: Catalog, *, out: Path, **options):
        issues = catalog.validate(loaded)
        out.mkdir(parents=True, exist_ok=True)
        files = {
            "review.md": catalog_report.render_review(loaded, issues),
            "review.csv": catalog_report.render_csv(loaded),
            "map.md": catalog_report.render_map(loaded),
        }
        for name, text in files.items():
            (out / name).write_text(text, encoding="utf-8")
        self.stdout.write(f"Wrote {', '.join(files)} to {out} ({len(loaded.questions)} questions).")

    def _review(
        self, loaded: Catalog, *, directory: Path, from_csv=None, status=None, reviewer=None, notes="", ids=None, topics=None, **options
    ):
        if bool(from_csv) == bool(status):
            raise CommandError("Give either --from-csv, or --status for the questions to decide on.")
        if from_csv:
            reviews, issues = catalog_report.apply_review_csv(loaded, from_csv.read_text(encoding="utf-8"))
        else:
            chosen = self._chosen(loaded, ids, topics)
            if not chosen:
                raise CommandError("Choose the questions with --id or --topic.")
            if status != "draft" and not reviewer:
                raise CommandError("A decision needs --reviewer.")
            reviews, issues = {key: dict(value) for key, value in loaded.reviews.items()}, []
            for question in chosen:
                decided = {"status": status, "reviewer": reviewer or "", "date": date.today().isoformat(), "notes": notes}
                reviews[question.id] = {key: value for key, value in decided.items() if value}
        for issue in issues:
            self.stdout.write(str(issue))
        if any(issue.level == "error" for issue in issues):
            raise CommandError("Nothing was written: fix the rows above.")
        changed = sum(reviews.get(key) != loaded.reviews.get(key) for key in set(reviews) | set(loaded.reviews))
        (directory / catalog.REVIEWS_FILE).write_text(catalog_report.render_reviews(reviews), encoding="utf-8")
        self.stdout.write(f"Recorded {changed} decisions in {catalog.REVIEWS_FILE}.")

    def _chosen(self, loaded: Catalog, ids, topics) -> list[Question]:
        known = loaded.by_id()
        if missing := [item for item in ids or [] if item not in known]:
            raise CommandError(f"Not questions: {', '.join(missing)}")
        return [question for question in loaded.questions if question.id in (ids or []) or question.topic in (topics or [])]

    def _eval(
        self,
        loaded: Catalog,
        *,
        org,
        ids=None,
        topics=None,
        status=None,
        source=None,
        limit=None,
        include_planned=False,
        no_variants=False,
        json_out=None,
        **options,
    ):
        if not settings.SEED_AGENT_ENABLED:
            raise CommandError("The SEED Agent is not enabled (SEED_AGENT_ENABLED).")
        from seed.agent.columns import property_columns
        from seed.agent.llm import AgentLLM
        from seed.agent.org_agent import OrgAgent, build_fields
        from seed.lib.superperms.orgs.models import Organization

        organization = Organization.objects.filter(pk=org).first()
        if organization is None:
            raise CommandError(f"No organization with id {org}.")
        everything = not ids and not topics
        questions = [
            question
            for question in loaded.questions
            if (everything or question.id in (ids or []) or question.topic in (topics or []))
            and (status is None or question.status == status)
            and (source is None or question.source == source)
        ]
        if limit:
            questions = questions[:limit]
        llm = AgentLLM()
        agent = OrgAgent(llm)
        columns = property_columns(organization.id)
        levels = reports.levels_of(organization)

        def planner(text: str):
            return agent.plan(llm, text, [], build_fields(organization, text, columns), levels)

        outcomes = catalog_eval.evaluate(
            questions,
            planner,
            facts=catalog.facts_of(organization),
            chart_columns=charts.chartable_columns(columns),
            include_planned=include_planned,
            include_variants=not no_variants,
        )
        for outcome in outcomes:
            if outcome.state != catalog_eval.SKIP:
                detail = f"\n        {outcome.detail}" if outcome.detail else ""
                self.stdout.write(f"{outcome.state.upper():5} {outcome.id}  {outcome.text}{detail}")
        counts = catalog_eval.summarize(outcomes)
        self.stdout.write(f"{counts['pass']} understood, {counts['fail']} not, {counts['skip']} skipped.")
        if json_out:
            json_out.write_text(json.dumps([vars(outcome) for outcome in outcomes], indent=2, ensure_ascii=False), encoding="utf-8")
        if counts["fail"]:
            raise CommandError("The agent does not understand some of the catalog's questions.")
