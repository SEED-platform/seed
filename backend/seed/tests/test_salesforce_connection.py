"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase

from seed.utils.salesforce import check_salesforce_connection

# The test Salesforce org's My Domain URL and the OAuth 2.0 Client Credentials of its External Client App
HAS_LIVE_SALESFORCE_CREDENTIALS = all(
    [
        settings.SF_DOMAIN,
        settings.SF_CONSUMER_KEY,
        settings.SF_CONSUMER_SECRET,
    ]
)


def salesforce_connection_params():
    """Build Salesforce connection params from settings, in the form `seed.utils.salesforce.retrieve_connection_params` returns"""
    return {
        "my_domain_url": settings.SF_DOMAIN,
        "consumer_key": settings.SF_CONSUMER_KEY,
        "consumer_secret": settings.SF_CONSUMER_SECRET,
    }


class SalesforceConnectionTests(SimpleTestCase):
    """Standalone Salesforce connectivity check.

    This is intentionally isolated from ``SalesforceViewTests`` (no database,
    no orgs/columns/labels/mappings setup) so it can be run on its own to debug
    live Salesforce connectivity -- for example on CI runs where the
    environment or source IP differs (Dependabot PRs, forks, etc.):

        uv run python manage.py test \\
            seed.tests.test_salesforce_connection.SalesforceConnectionTests.test_salesforce_connection \\
            --settings=config.settings.docker_test

    It authenticates with the OAuth 2.0 Client Credentials Flow, using the same
    connection path as the application. The test skips when any of
    ``SF_DOMAIN``, ``SF_CONSUMER_KEY``, and ``SF_CONSUMER_SECRET`` is not
    configured, so it is a no-op in environments without the secrets; when all
    of them are set, invalid credentials fail the test.
    """

    @skipUnless(HAS_LIVE_SALESFORCE_CREDENTIALS, "Salesforce integration credentials are not configured for this test environment")
    def test_salesforce_connection(self):
        params = salesforce_connection_params()
        status, message, client = check_salesforce_connection(params)

        # Non-secret context to make CI failures easy to diagnose. The consumer
        # key and secret are deliberately never included here.
        context = f"my_domain_url={params['my_domain_url']!r}"

        self.assertTrue(status, msg=f"Salesforce connection failed ({context}): {message}")
        self.assertIsNone(message, msg=f"Unexpected Salesforce connection message ({context}): {message}")
        self.assertIsNotNone(client, msg=f"Salesforce client was not created ({context})")
