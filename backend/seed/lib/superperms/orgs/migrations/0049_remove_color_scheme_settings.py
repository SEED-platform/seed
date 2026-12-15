# Generated manually to remove the color schemes that were saved for each user in each organization. A user's color scheme
# is now saved once, as `SEEDUser.color_scheme`, and everyone starts with its default ("auto").

from django.db import migrations


def remove_color_scheme_settings(apps, schema_editor):
    OrganizationUser = apps.get_model("orgs", "OrganizationUser")
    # Unlike `has_key`, this only matches objects, and not lists or strings (the API doesn't validate settings)
    for org_user in OrganizationUser.objects.filter(settings__colorScheme__isnull=False):
        del org_user.settings["colorScheme"]
        org_user.save(update_fields=["settings"])


class Migration(migrations.Migration):
    dependencies = [
        ("orgs", "0048_encrypt_credentials"),
    ]

    operations = [
        migrations.RunPython(remove_color_scheme_settings, migrations.RunPython.noop),
    ]
