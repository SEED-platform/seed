"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import contextlib
import datetime as dt
import io

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase
from django_celery_beat.models import CrontabSchedule, PeriodicTask

from seed.lib.superperms.orgs.models import Organization
from seed.models import Column, SalesforceConfig, SalesforceMapping
from seed.models import StatusLabel as Label
from seed.serializers.salesforce_configs import SalesforceConfigSerializer
from seed.utils.encrypt import encrypt_secret
from seed.utils.salesforce import AUTO_SYNC_NAME, credentials_configured, retrieve_connection_params

BEFORE = [("seed", "0260_encrypt_credentials")]
AFTER = [("seed", "0261_salesforce_oauth_client_credentials")]
LEGACY_COLUMNS = {"url", "username", "password", "security_token", "domain"}
OAUTH_COLUMNS = {"my_domain_url", "consumer_key", "consumer_secret"}


class SalesforceOAuthMigrationTests(TestCase):
    """Tests of seed migration 0261, which replaces the legacy Salesforce credentials with OAuth 2.0 Client Credentials"""

    def migrate(self, targets):
        """Migrate the test database (within the test's transaction) and return the historical apps and the output"""
        # Check the deferred foreign keys of rows inserted earlier in the transaction (and of later rows when they are
        # inserted), whose pending checks would otherwise block altering their tables
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            executor.migrate(targets)
        return executor.loader.project_state(targets).apps, stdout.getvalue()

    def columns(self):
        with connection.cursor() as cursor:
            return {column.name for column in connection.introspection.get_table_description(cursor, SalesforceConfig._meta.db_table)}

    def test_migration_discards_legacy_credentials_and_keeps_the_configuration(self):
        org = Organization.objects.create(name="Salesforce org")
        labels = {name: Label.objects.create(name=name, super_organization=org) for name in ("Indication", "Violation", "Compliance")}
        benchmark_column = Column.objects.create(
            table_name="PropertyState", column_name="Benchmark ID", organization=org, is_extra_data=True
        )
        mapping = SalesforceMapping.objects.create(salesforce_fieldname="Site_EUI__c", column=benchmark_column, organization=org)
        crontab = CrontabSchedule.objects.create(minute="30", hour="4", timezone="UTC")
        task = PeriodicTask.objects.create(
            crontab=crontab, name=f"{AUTO_SYNC_NAME}{org.id}", task="seed.tasks.sync_salesforce", args=f"[{org.id}]"
        )
        last_update_date = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)

        # a configuration with legacy credentials
        old_apps, _output = self.migrate(BEFORE)
        assert self.columns() >= LEGACY_COLUMNS
        assert not OAUTH_COLUMNS & self.columns()
        legacy_credentials = {
            "url": "https://example.lightning.force.com",
            "username": "integration@example.com",
            "password": encrypt_secret("legacy-password"),
            "security_token": encrypt_secret("legacy-token"),
            "domain": "test",
        }
        settings = {
            "indication_label_id": labels["Indication"].id,
            "violation_label_id": labels["Violation"].id,
            "compliance_label_id": labels["Compliance"].id,
            "seed_benchmark_id_column_id": benchmark_column.id,
            "unique_benchmark_id_fieldname": "Salesforce_Benchmark_ID__c",
            "status_fieldname": "Status__c",
            "cycle_fieldname": "Cycle__c",
            "account_rec_type": "012000000000001",
            "logging_email": "sync@example.com",
            "update_at_hour": 4,
            "update_at_minute": 30,
            "delete_label_after_sync": True,
            "last_update_date": last_update_date,
        }
        config_id = (
            old_apps.get_model("seed", "SalesforceConfig").objects.create(organization_id=org.id, **legacy_credentials, **settings).id
        )

        _apps, output = self.migrate(AFTER)

        # the legacy credentials are gone, and the new ones start unconfigured
        assert not LEGACY_COLUMNS & self.columns()
        assert self.columns() >= OAUTH_COLUMNS
        assert "Discarded the legacy Salesforce credentials of 1 Salesforce configuration(s)." in output
        assert "legacy-password" not in output
        config = SalesforceConfig.objects.get(pk=config_id)
        assert (config.my_domain_url, config.consumer_key, config.consumer_secret) == (None, None, None)
        assert SalesforceConfigSerializer(config).data["consumer_secret_configured"] is False
        assert not credentials_configured(retrieve_connection_params(org.id))

        # the rest of the configuration, the mapping, and the sync schedule are kept
        assert config.organization_id == org.id
        assert {name: getattr(config, name) for name in settings} == settings
        assert SalesforceMapping.objects.get(pk=mapping.pk).column_id == benchmark_column.id
        task.refresh_from_db()
        assert task.enabled
        assert (task.crontab.hour, task.crontab.minute) == ("4", "30")

        # reversing the migration only restores empty legacy columns
        old_apps, _output = self.migrate(BEFORE)
        old_config = old_apps.get_model("seed", "SalesforceConfig").objects.get(pk=config_id)
        assert {name: getattr(old_config, name) for name in legacy_credentials} == dict.fromkeys(legacy_credentials)
        assert old_config.status_fieldname == "Status__c"

        _apps, output = self.migrate(AFTER)
        assert "Discarded the legacy Salesforce credentials of 1 Salesforce configuration(s)." in output
        assert SalesforceConfig.objects.filter(pk=config_id).exists()
