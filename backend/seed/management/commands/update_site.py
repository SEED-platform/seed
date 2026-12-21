"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.contrib.sites.models import Site
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Updates the django site, whose domain is used in the links in emails"

    def add_arguments(self, parser):
        parser.add_argument("-n", "--name", help="Sets the site name")
        parser.add_argument(
            "-d",
            "--domain",
            help="Sets the site domain: a host name and optional port, e.g., seed.example.org",
        )

    def handle(self, *_, **options):
        if options["name"] is None and options["domain"] is None:
            raise CommandError("Provide --domain, --name, or both")
        # Links are built as "<protocol>://<domain><path>", so a URL would break them
        if options["domain"] is not None and "/" in options["domain"]:
            raise CommandError(f"The domain must be a host name, not a URL: {options['domain']}")

        # SEED uses a single site (SITE_ID). With more, this could update one that emails don't use
        if (count := Site.objects.count()) != 1:
            raise CommandError(f"Expected one site, but found {count}")
        site = Site.objects.get()
        if options["name"] is not None:
            site.name = options["name"]
        if options["domain"] is not None:
            site.domain = options["domain"]
        try:
            site.full_clean()
        except ValidationError as e:
            raise CommandError(" ".join(e.messages)) from e
        site.save()

        self.stdout.write(
            self.style.SUCCESS(f"Updated the site to {site.domain} ({site.name}). Restart SEED so that every process uses it.")
        )
