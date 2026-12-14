"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Tests of the Salesforce OAuth 2.0 Client Credentials authentication, with Salesforce's HTTP API mocked (no database or
network access is needed).
"""

import base64
import contextlib
import logging
from unittest.mock import patch
from urllib.parse import parse_qs

import pytest
import requests
import responses
from django.test import SimpleTestCase, override_settings
from responses import matchers
from simple_salesforce.exceptions import SalesforceAuthenticationFailed

from seed.utils.salesforce import (
    CREDENTIAL_NAMES,
    DEPLOYMENT_DISABLED_MESSAGE,
    MIN_REAUTHENTICATION_INTERVAL,
    _salesforce_error_text,
    check_salesforce_connection,
)
from seed.utils.salesforce_domain import InvalidMyDomainURLError, normalize_my_domain_url, salesforce_login_domain

MY_DOMAIN_URL = "https://example.my.salesforce.com"
TOKEN_URL = f"{MY_DOMAIN_URL}/services/oauth2/token"
# The instance URL in the token response, which API requests must use
INSTANCE_URL = "https://example-instance.my.salesforce.com"
CONSUMER_KEY = "3MVG9-test-consumer-key"
CONSUMER_SECRET = "test-consumer-secret-5b9e"
PARAMS = {"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET}
BASIC_AUTH = "Basic " + base64.b64encode(f"{CONSUMER_KEY}:{CONSUMER_SECRET}".encode()).decode()


def token_response(number=1, instance_url=INSTANCE_URL):
    return {
        "access_token": f"access-token-{number}",
        "instance_url": instance_url,
        "id": f"{MY_DOMAIN_URL}/id/00D000000000001EAA/005000000000001AAA",
        "token_type": "Bearer",
        "issued_at": "1764806400000",
        "signature": "c2lnbmF0dXJl",
    }


class MyDomainURLTests(SimpleTestCase):
    VALID = {
        "https://example.my.salesforce.com": ("https://example.my.salesforce.com", "example.my"),
        "https://example.my.salesforce.com/": ("https://example.my.salesforce.com", "example.my"),
        "  HTTPS://Example.My.Salesforce.com  ": ("https://example.my.salesforce.com", "example.my"),
        # the host shown in Salesforce Setup
        "example.my.salesforce.com": ("https://example.my.salesforce.com", "example.my"),
        "https://example--sandbox.sandbox.my.salesforce.com": (
            "https://example--sandbox.sandbox.my.salesforce.com",
            "example--sandbox.sandbox.my",
        ),
        "example--uat.sandbox.my.salesforce.com/": ("https://example--uat.sandbox.my.salesforce.com", "example--uat.sandbox.my"),
        "https://example-dev-ed.develop.my.salesforce.com": (
            "https://example-dev-ed.develop.my.salesforce.com",
            "example-dev-ed.develop.my",
        ),
        "https://example-1234.scratch.my.salesforce.com": ("https://example-1234.scratch.my.salesforce.com", "example-1234.scratch.my"),
    }

    INVALID = [
        "",
        "   ",
        None,
        123,
        "http://example.my.salesforce.com",
        "ftp://example.my.salesforce.com",
        "//example.my.salesforce.com",
        # embedded credentials
        "https://user:password@example.my.salesforce.com",
        "https://evil.example.com\\@example.my.salesforce.com",
        "https://evil.example.com@example.my.salesforce.com",
        # ports
        "https://example.my.salesforce.com:443",
        "https://example.my.salesforce.com:8443",
        "https://example.my.salesforce.com:",
        # paths, queries, and fragments
        "https://example.my.salesforce.com/services/oauth2/token",
        "https://example.my.salesforce.com/lightning/page/home",
        "https://example.my.salesforce.com?next=https://evil.example.com",
        "https://example.my.salesforce.com/?",
        "https://example.my.salesforce.com#fragment",
        "https://evil.example.com/example.my.salesforce.com",
        # generic login hosts, Lightning Experience and Setup URLs, and the library-specific form
        "https://login.salesforce.com",
        "https://test.salesforce.com",
        "test.salesforce.com",
        "test",
        "login",
        "example.my",
        "https://example.lightning.force.com",
        "https://example.my.salesforce-setup.com",
        "https://example.my.site.com",
        # other hosts, including lookalikes
        "https://evil.example.com",
        "https://example.my.salesforce.com.evil.example.com",
        "https://examplemy.salesforce.com",
        "https://example.salesforce.com",
        "https://my.salesforce.com",
        "https://a.b.example.my.salesforce.com",
        "https://-example.my.salesforce.com",
        "https://example-.my.salesforce.com",
        "https://example.my.salesforce.com.",
        "https://exämple.my.salesforce.com",
        "https://192.168.0.1",
        "https://[::1]",
        "https://[::1",
        # whitespace and control characters
        "https://exa mple.my.salesforce.com",
        "https://example.my.sales\nforce.com",
        "https://example.my.salesforce.com\x00",
        "https://" + "a" * 300 + ".my.salesforce.com",
    ]

    def test_valid_my_domain_urls(self):
        for value, (canonical, login_domain) in self.VALID.items():
            with self.subTest(value=value):
                assert normalize_my_domain_url(value) == canonical
                assert salesforce_login_domain(value) == login_domain
                # normalization is idempotent
                assert normalize_my_domain_url(canonical) == canonical

    def test_invalid_my_domain_urls(self):
        for value in self.INVALID:
            with self.subTest(value=value):
                with pytest.raises(InvalidMyDomainURLError) as excinfo:
                    normalize_my_domain_url(value)
                # the message is actionable
                assert "Enter your Salesforce My Domain URL, such as https://example.my.salesforce.com" in str(excinfo.value)
                with pytest.raises(InvalidMyDomainURLError):
                    salesforce_login_domain(value)

    def test_messages_explain_common_mistakes(self):
        cases = {
            "http://example.my.salesforce.com": "must start with https://",
            "https://user:password@example.my.salesforce.com": "must not include a username or password",
            "https://example.my.salesforce.com:443": "must not include a port",
            "https://example.my.salesforce.com/lightning": "must not include a path",
            "https://login.salesforce.com": "is not supported for the OAuth 2.0 Client Credentials Flow",
            "https://example.lightning.force.com": "not a My Domain URL",
            "https://evil.example.com": "is not a Salesforce My Domain host",
        }
        for value, expected in cases.items():
            with self.subTest(value=value), self.assertRaisesMessage(InvalidMyDomainURLError, expected):
                normalize_my_domain_url(value)
        # embedded credentials are never echoed
        with pytest.raises(InvalidMyDomainURLError) as excinfo:
            normalize_my_domain_url("https://user:hunter2@example.my.salesforce.com")
        assert "hunter2" not in str(excinfo.value)


@override_settings(SEED_SALESFORCE_ENABLED=True)
class SalesforceClientCredentialsTests(SimpleTestCase):
    @contextlib.contextmanager
    def assert_logs(self, level="INFO"):
        """Capture the module's logs (the test settings disable logging below ERROR)"""
        previous = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        try:
            with self.assertLogs("seed.utils.salesforce", level=level) as logs:
                yield logs
        finally:
            logging.disable(previous)

    def assert_no_secrets(self, *texts):
        for text in texts:
            assert CONSUMER_SECRET not in text
            assert BASIC_AUTH.split()[1] not in text
            assert "access-token" not in text

    def add_token_response(self, url=TOKEN_URL, **kwargs):
        return responses.add(
            responses.POST,
            url,
            json=token_response(**kwargs),
            match=[
                matchers.urlencoded_params_matcher({"grant_type": "client_credentials"}),
                matchers.header_matcher({"Authorization": BASIC_AUTH}),
            ],
        )

    @responses.activate
    def test_authenticates_with_client_credentials(self):
        self.add_token_response()

        with patch("simple_salesforce.login.soap_login") as soap_login:
            status, message, client = check_salesforce_connection(PARAMS)

        assert (status, message) == (True, None)
        soap_login.assert_not_called()
        connection = client.connection
        assert connection.auth_type == "client-credentials"
        assert connection.session_id == "access-token-1"
        # API requests use the instance URL from the token response
        assert connection.sf_instance == "example-instance.my.salesforce.com"
        assert connection.base_url.startswith(f"{INSTANCE_URL}/services/data/")

        # one token request to the My Domain, with the client credentials grant and no username or password
        assert len(responses.calls) == 1
        request = responses.calls[0].request
        assert request.url == TOKEN_URL
        assert parse_qs(str(request.body)) == {"grant_type": ["client_credentials"]}
        assert request.headers["Authorization"] == BASIC_AUTH

        # REST requests go to the instance URL with the access token
        responses.add(
            responses.GET,
            f"{connection.base_url}query/",
            json={"totalSize": 0, "done": True, "records": []},
            match=[matchers.header_matcher({"Authorization": "Bearer access-token-1"})],
        )
        assert client.find_contact_by_email("contact@example.com") == {}
        assert len(responses.calls) == 2

    @responses.activate
    def test_sandbox_my_domain(self):
        sandbox_url = "https://example--sandbox.sandbox.my.salesforce.com"
        self.add_token_response(url=f"{sandbox_url}/services/oauth2/token", instance_url=sandbox_url)

        status, message, client = check_salesforce_connection({**PARAMS, "my_domain_url": f"{sandbox_url}/"})

        assert (status, message) == (True, None)
        assert client.connection.sf_instance == "example--sandbox.sandbox.my.salesforce.com"

    @responses.activate
    def test_missing_credentials_make_no_request(self):
        for key, name in CREDENTIAL_NAMES.items():
            for value in ("", None):
                with self.subTest(key=key, value=value), patch("seed.utils.salesforce.SalesforceClient") as client_class:
                    status, message, client = check_salesforce_connection({**PARAMS, key: value})

                    assert (status, client) == (False, None)
                    assert message.startswith("Salesforce credentials are not configured.")
                    assert "External Client App" in message
                    assert f"Missing: {name}." in message
                    client_class.assert_not_called()

        status, message, _client = check_salesforce_connection({})
        assert not status
        assert "Missing: My Domain URL, consumer key, consumer secret." in message
        assert len(responses.calls) == 0

    @responses.activate
    def test_invalid_my_domain_url_makes_no_request(self):
        for my_domain_url in ("https://evil.example.com", "https://login.salesforce.com", "http://example.my.salesforce.com", "test"):
            with self.subTest(my_domain_url=my_domain_url), patch("seed.utils.salesforce.SalesforceClient") as client_class:
                # the URL is checked before the other credentials
                status, message, client = check_salesforce_connection({**PARAMS, "my_domain_url": my_domain_url, "consumer_secret": ""})

                assert (status, client) == (False, None)
                assert message.startswith("Invalid Salesforce My Domain URL.")
                client_class.assert_not_called()
        assert len(responses.calls) == 0

    @responses.activate
    def test_rejected_credentials(self):
        cases = [
            (
                {"error": "invalid_client_id", "error_description": "client identifier invalid"},
                "Salesforce did not recognize the consumer key.",
                "(Salesforce error: invalid_client_id: client identifier invalid)",
            ),
            (
                {"error": "invalid_client", "error_description": "invalid client credentials"},
                "Salesforce rejected the consumer key or consumer secret.",
                "(Salesforce error: invalid_client: invalid client credentials)",
            ),
            (
                {"error": "invalid_grant", "error_description": "no client credentials user enabled"},
                "Run As (execution) user",
                "(Salesforce error: invalid_grant: no client credentials user enabled)",
            ),
            (
                {"error": "unsupported_grant_type", "error_description": "request not supported on this domain"},
                "Salesforce did not accept the client credentials grant.",
                "(Salesforce error: unsupported_grant_type: request not supported on this domain)",
            ),
            # unknown errors are reported generically, and unexpected content isn't shown
            (
                {"error": "new_error", "error_description": f"<b>{CONSUMER_SECRET}</b>"},
                "Salesforce rejected the authentication request.",
                "(Salesforce error: new_error)",
            ),
            ({"error": "Not A Code!", "error_description": "x" * 500}, "Salesforce rejected the authentication request.", None),
            ({"error": None}, "Salesforce rejected the authentication request.", None),
        ]
        for body, expected, details in cases:
            with self.subTest(body=body):
                responses.reset()
                responses.add(responses.POST, TOKEN_URL, json=body, status=400)

                with self.assert_logs("WARNING") as logs:
                    status, message, client = check_salesforce_connection(PARAMS)

                assert (status, client) == (False, None)
                assert message.startswith(expected) or expected in message
                if details:
                    assert message.endswith(details)
                else:
                    assert "(Salesforce error" not in message
                assert "<b>" not in message
                assert "x" * 201 not in message
                self.assert_no_secrets(message, *logs.output)
                # failures are logged without tracebacks, whose frames hold the secret
                assert all(record.exc_info is None for record in logs.records)
                assert len(responses.calls) == 1

    @responses.activate
    def test_salesforce_unavailable(self):
        cases = [
            (503, "Salesforce is unavailable (HTTP 503). Try again later."),
            (429, "Salesforce is unavailable (HTTP 429). Try again later."),
            (404, f"Salesforce returned an unexpected response (HTTP 404). Check that {MY_DOMAIN_URL} is your My Domain URL."),
        ]
        for status_code, expected in cases:
            with self.subTest(status_code=status_code):
                responses.reset()
                responses.add(
                    responses.POST, TOKEN_URL, body="<html>Service Unavailable</html>", status=status_code, content_type="text/html"
                )

                status, message, client = check_salesforce_connection(PARAMS)

                assert (status, message, client) == (False, expected, None)

    @responses.activate
    def test_network_errors(self):
        cases = [
            (requests.ReadTimeout("Read timed out."), f"Salesforce at {MY_DOMAIN_URL} did not respond. Try again later."),
            (
                requests.ConnectionError("Name or service not known"),
                f"Could not connect to Salesforce at {MY_DOMAIN_URL}. Check that it is your My Domain URL, or try again later.",
            ),
        ]
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                responses.reset()
                responses.add(responses.POST, TOKEN_URL, body=error)

                with self.assert_logs("WARNING") as logs:
                    status, message, client = check_salesforce_connection(PARAMS)

                assert (status, message, client) == (False, expected, None)
                assert all(record.exc_info is None for record in logs.records)
                self.assert_no_secrets(*logs.output)

    @responses.activate
    def test_unexpected_token_response(self):
        # a successful response without an instance URL
        responses.add(responses.POST, TOKEN_URL, json={"access_token": "access-token-1"})

        status, message, client = check_salesforce_connection(PARAMS)

        assert (status, client) == (False, None)
        assert message == f"Could not connect to Salesforce at {MY_DOMAIN_URL} (AttributeError)."

    @responses.activate
    @patch("seed.utils.salesforce.MIN_REAUTHENTICATION_INTERVAL", 0)
    def test_reauthenticates_when_the_access_token_expires(self):
        self.add_token_response(number=1)
        self.add_token_response(number=2)
        _status, _message, client = check_salesforce_connection(PARAMS)
        connection = client.connection
        expired = [{"message": "Session expired or invalid", "errorCode": "INVALID_SESSION_ID"}]

        # a query (simple_salesforce.Salesforce)
        query_url = f"{connection.base_url}query/"
        responses.add(
            responses.GET, query_url, json=expired, status=401, match=[matchers.header_matcher({"Authorization": "Bearer access-token-1"})]
        )
        responses.add(
            responses.GET,
            query_url,
            json={"totalSize": 0, "done": True, "records": []},
            match=[matchers.header_matcher({"Authorization": "Bearer access-token-2"})],
        )
        assert client.find_contact_by_email("contact@example.com") == {}
        assert [call.request.url for call in responses.calls].count(TOKEN_URL) == 2
        assert connection.session_id == "access-token-2"

        # an update (simple_salesforce.SFType), with the refreshed token
        self.add_token_response(number=3)
        benchmark_url = f"{connection.base_url}sobjects/Benchmark__c/a01000000000001AAA"
        responses.add(
            responses.PATCH,
            benchmark_url,
            json=expired,
            status=401,
            match=[matchers.header_matcher({"Authorization": "Bearer access-token-2"})],
        )
        responses.add(
            responses.PATCH, benchmark_url, status=204, match=[matchers.header_matcher({"Authorization": "Bearer access-token-3"})]
        )
        assert client.update_benchmark("a01000000000001AAA", Status__c="Compliant") == 204
        assert [call.request.url for call in responses.calls].count(TOKEN_URL) == 3

    @responses.activate
    def test_reauthentication_is_limited(self):
        """
        If Salesforce rejects every new access token, the client authenticates again at most once per interval. Record
        reads and writes (simple-salesforce's SFType) would otherwise retry until Python's recursion limit.
        """
        for i in range(10):
            self.add_token_response(number=i)
        _status, _message, client = check_salesforce_connection(PARAMS)
        connection = client.connection
        expired = [{"message": "Session expired or invalid", "errorCode": "INVALID_SESSION_ID"}]
        responses.add(responses.GET, f"{connection.base_url}query/", json=expired, status=401)
        responses.add(responses.PATCH, f"{connection.base_url}sobjects/Benchmark__c/a01000000000001AAA", json=expired, status=401)
        responses.add(responses.GET, f"{connection.base_url}sobjects/Benchmark__c/a01000000000001AAA", json=expired, status=401)

        def token_requests():
            return [call.request.url for call in responses.calls].count(TOKEN_URL)

        with patch("seed.utils.salesforce.time") as mock_time:
            mock_time.monotonic.return_value = 1000.0

            # one new token, which Salesforce rejects too
            with pytest.raises(SalesforceAuthenticationFailed) as excinfo:
                client.update_benchmark("a01000000000001AAA", Status__c="Compliant")
            assert excinfo.value.code == "access_token_rejected"
            assert token_requests() == 2

            # no more within the interval, whatever the call
            mock_time.monotonic.return_value = 1000.0 + MIN_REAUTHENTICATION_INTERVAL - 1
            for call in (
                lambda: client.connection.query("SELECT Id FROM Account"),
                lambda: client.connection.Benchmark__c.get("a01000000000001AAA"),
                lambda: client.update_benchmark("a01000000000001AAA", Status__c="Compliant"),
            ):
                with pytest.raises(SalesforceAuthenticationFailed):
                    call()
            assert token_requests() == 2

            # but an access token that expires later is replaced
            mock_time.monotonic.return_value = 1000.0 + MIN_REAUTHENTICATION_INTERVAL
            with pytest.raises(SalesforceAuthenticationFailed):
                client.connection.query("SELECT Id FROM Account")
            assert token_requests() == 3

        # the error is sanitized like a failed connection
        message = _salesforce_error_text(excinfo.value)
        assert message.startswith("Salesforce rejected a new access token as soon as it was issued.")
        assert message.endswith("(Salesforce error: access_token_rejected)")

    @responses.activate
    @override_settings(SEED_SALESFORCE_ENABLED=False)
    def test_disabled_deployment_makes_no_request(self):
        with patch("seed.utils.salesforce.SalesforceClient") as client_class:
            assert check_salesforce_connection(PARAMS) == (False, DEPLOYMENT_DISABLED_MESSAGE, None)
        client_class.assert_not_called()
        assert len(responses.calls) == 0
