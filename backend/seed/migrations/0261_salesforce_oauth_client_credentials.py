from django.db import migrations, models

# The legacy username/password/security-token credentials (and the instance URL and sandbox domain they were used
# with), which the OAuth 2.0 Client Credentials can't be derived from
LEGACY_CREDENTIAL_FIELDS = ("url", "username", "password", "security_token", "domain")


def discard_legacy_credentials(apps, schema_editor):
    """Clear the legacy credentials before their columns are dropped"""
    SalesforceConfig = apps.get_model("seed", "SalesforceConfig")
    count = SalesforceConfig._base_manager.update(**dict.fromkeys(LEGACY_CREDENTIAL_FIELDS))
    if count:
        print(
            f"Discarded the legacy Salesforce credentials of {count} Salesforce configuration(s). Enter the My Domain URL, "
            "consumer key, and consumer secret of each organization's Salesforce External Client App in Organization Settings "
            "to resume Salesforce synchronization."
        )


class Migration(migrations.Migration):
    """
    Replace the Salesforce username/password/security-token authentication with the OAuth 2.0 Client Credentials Flow.

    This intentionally and irreversibly destroys the stored legacy Salesforce credentials: they are cleared and their
    columns dropped. The Salesforce configurations themselves (labels, columns, field names, mappings, the sync
    schedule, and the last update date) are kept. The new credential fields start empty, so synchronization is skipped
    until an organization enters its External Client App's credentials. Reversing this migration only restores empty
    legacy columns; it can't restore the destroyed credentials.
    """

    dependencies = [
        ("seed", "0260_encrypt_credentials"),
    ]

    operations = [
        migrations.RunPython(discard_legacy_credentials, migrations.RunPython.noop, elidable=True),
        migrations.RemoveField(model_name="salesforceconfig", name="url"),
        migrations.RemoveField(model_name="salesforceconfig", name="username"),
        migrations.RemoveField(model_name="salesforceconfig", name="password"),
        migrations.RemoveField(model_name="salesforceconfig", name="security_token"),
        migrations.RemoveField(model_name="salesforceconfig", name="domain"),
        migrations.AddField(
            model_name="salesforceconfig",
            name="my_domain_url",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="salesforceconfig",
            name="consumer_key",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="salesforceconfig",
            name="consumer_secret",
            field=models.TextField(blank=True, null=True),
        ),
    ]
