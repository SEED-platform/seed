"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.contrib.staticfiles.apps import StaticFilesConfig as DjangoStaticFilesConfig


class StaticFilesConfig(DjangoStaticFilesConfig):
    # Files in the static directories that aren't for browsers: package manifests and lockfiles (exact dependency versions
    # help attackers), agent guides, and a library's demo page. collectstatic and the DEBUG static view in config/views.py
    # leave them out (runserver's own static handler doesn't, but it only serves files that are in the repository anyway)
    ignore_patterns = [
        *DjangoStaticFilesConfig.ignore_patterns,
        "AGENTS.md",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "node_modules/ol-ext/index.html",
    ]
