"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The kinds of document a property can have (a building energy model, a feasibility report, an audit report, other), and the
XML, text and Markdown files they take. Only the choices change: no table does.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("seed", "0262_agent_trigram_indexes"),
    ]

    operations = [
        migrations.AlterField(
            model_name="inventorydocument",
            name="category",
            field=models.IntegerField(
                choices=[(2, "Building energy model"), (1, "Feasibility Report"), (3, "Audit Report"), (0, "Other")], default=0
            ),
        ),
        migrations.AlterField(
            model_name="inventorydocument",
            name="file_type",
            field=models.IntegerField(
                choices=[(0, "Unknown"), (1, "PDF"), (2, "OSM"), (3, "IDF"), (4, "DXF"), (5, "DOCX"), (6, "XML"), (7, "TXT"), (8, "MD")],
                default=0,
            ),
        ),
    ]
