"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from importlib import import_module

import pytest
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

INDEXES = {"element_description_trgm", "property_measure_name_trgm", "property_measure_desc_trgm"}


# Else pytest runs a SimpleTestCase on the configured database and not on the test one
@pytest.mark.usefixtures("django_db_setup")
class TrigramIndexMigrationTests(SimpleTestCase):
    """Not a TestCase: PostgreSQL builds an index concurrently only outside a transaction. It leaves the database as it was."""

    databases = {"default"}

    def test_the_migration_runs_again_after_a_run_that_was_interrupted(self):
        # The test database has every index, as if the first run stopped after them and before it was recorded
        self.assertEqual(self.valid_indexes(), INDEXES)
        migration = import_module("seed.migrations.0262_agent_trigram_indexes").Migration("0262_agent_trigram_indexes", "seed")
        before = MigrationLoader(connection).project_state(("seed", "0261_agent"))

        with connection.schema_editor(atomic=False) as editor:
            migration.apply(before, editor)

        self.assertEqual(self.valid_indexes(), INDEXES)

    @staticmethod
    def valid_indexes():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid WHERE i.indisvalid AND c.relname = ANY(%s)",
                [list(INDEXES)],
            )
            return {name for (name,) in cursor.fetchall()}
