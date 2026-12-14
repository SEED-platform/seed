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


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("seed", "0261_agent"),
    ]

    operations = [
        TrigramExtension(),
        AddIndexConcurrently(model_name="element", index=trigram_index("description", "element_description_trgm")),
        AddIndexConcurrently(model_name="propertymeasure", index=trigram_index("property_measure_name", "property_measure_name_trgm")),
        AddIndexConcurrently(model_name="propertymeasure", index=trigram_index("description", "property_measure_desc_trgm")),
    ]
