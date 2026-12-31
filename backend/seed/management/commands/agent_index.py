"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from seed.agent.indexing import (
    ALL,
    PENDING,
    building_files_to_read,
    documents_to_read,
    queue_building_files,
    queue_documents,
    queue_sources,
    sources_to_read,
)
from seed.lib.superperms.orgs.models import Organization


class Command(BaseCommand):
    help = (
        "Have the SEED Agent read property documents and reference files: those never read, failed or stuck (default), "
        "or all of them (after changing the embedding model)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--org", type=int, action="append", dest="organizations", help="Organization id (repeatable); all if omitted")
        parser.add_argument("--all", action="store_const", const=ALL, default=PENDING, dest="mode", help="Read everything again")
        parser.add_argument("--documents", action="store_true", help="Only property documents and BuildingSync/HPXML files")
        parser.add_argument("--knowledge", action="store_true", help="Only reference files")
        parser.add_argument("--sync", action="store_true", help="Read here, one at a time, instead of queueing to Celery")

    def handle(self, *args, organizations=None, mode=PENDING, documents=False, knowledge=False, sync=False, **options):
        if not settings.SEED_AGENT_ENABLED:
            raise CommandError("The SEED Agent is not enabled (SEED_AGENT_ENABLED).")
        orgs = [None]
        if organizations:
            orgs = list(Organization.objects.filter(pk__in=organizations))
            if missing := set(organizations) - {org.pk for org in orgs}:
                raise CommandError(f"No organization with id {', '.join(map(str, sorted(missing)))}.")
        both = not (documents or knowledge)

        # --sync reads each file here instead of queueing it
        run = (lambda task, *task_args: task(*task_args)) if sync else None
        queued_documents = queued_sources = 0
        for org in orgs:
            if documents or both:
                queued_documents += queue_documents(documents_to_read(mode, organization=org).values_list("pk", flat=True), run)
                queued_documents += queue_building_files(building_files_to_read(mode, organization=org).values_list("pk", flat=True), run)
            if knowledge or both:
                queued_sources += queue_sources(sources_to_read(mode, organization=org).values_list("pk", flat=True), run)
        verb = "Read" if sync else "Queued"
        self.stdout.write(f"{verb} {queued_documents} documents and {queued_sources} reference files.")
