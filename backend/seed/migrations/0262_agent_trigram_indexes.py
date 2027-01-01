# Indexes for the SEED Agent's "which buildings mention" search (case-insensitive substring matches), built without locking
# writes to these large tables

import django.contrib.postgres.indexes
import django.db.models.functions.text
from django.contrib.postgres.operations import AddIndexConcurrently, TrigramExtension
from django.db import migrations


def trigram_index(field, name):
    return django.contrib.postgres.indexes.GinIndex(
        django.contrib.postgres.indexes.OpClass(django.db.models.functions.text.Upper(field), name="gin_trgm_ops"), name=name
    )


def add_trigram_index(model_name, field, name):
    """
    Drops what an interrupted run left, then builds the index: this migration has no transaction to undo a part of it, and an
    index that exists (perhaps an invalid one, from a build that stopped partway) would fail every later `migrate`
    """
    return (
        migrations.RunSQL(f"DROP INDEX CONCURRENTLY IF EXISTS {name}", migrations.RunSQL.noop),
        AddIndexConcurrently(model_name=model_name, index=trigram_index(field, name)),
    )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("seed", "0261_agent"),
    ]

    operations = [
        TrigramExtension(),
        *add_trigram_index("element", "description", "element_description_trgm"),
        *add_trigram_index("propertymeasure", "property_measure_name", "property_measure_name_trgm"),
        *add_trigram_index("propertymeasure", "description", "property_measure_desc_trgm"),
    ]
