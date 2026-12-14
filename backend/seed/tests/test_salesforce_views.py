"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import datetime
from unittest import skipUnless
from unittest.mock import Mock, patch

import pytest
import requests
from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils.timezone import get_current_timezone
from django_celery_beat.models import PeriodicTask
from seed_salesforce.salesforce_client import SalesforceClient
from simple_salesforce.exceptions import SalesforceAuthenticationFailed, SalesforceMalformedRequest

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import ROLE_MEMBER
from seed.models import Column, PropertyView, SalesforceConfig, SalesforceMapping
from seed.models import StatusLabel as Label
from seed.tasks import sync_salesforce
from seed.test_helpers.fake import (
    FakeColumnFactory,
    FakeColumnListProfileFactory,
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
)
from seed.tests.util import AccessLevelBaseTestCase, DataMappingBaseTestCase
from seed.utils.encrypt import decrypt_secret, encrypt_secret, is_encrypted
from seed.utils.organizations import create_organization
from seed.utils.salesforce import (
    CREDENTIALS_NOT_CONFIGURED_MESSAGE,
    check_salesforce_connection,
    retrieve_connection_params,
    update_salesforce_property,
)
from seed.views.v3.label_inventories import LabelInventoryViewSet

# The test Salesforce org's My Domain URL and the OAuth 2.0 Client Credentials of its External Client App
HAS_LIVE_SALESFORCE_CREDENTIALS = all(
    [
        settings.SF_DOMAIN,
        settings.SF_CONSUMER_KEY,
        settings.SF_CONSUMER_SECRET,
    ]
)

MY_DOMAIN_URL = "https://example.my.salesforce.com"
SANDBOX_MY_DOMAIN_URL = "https://example--sandbox.sandbox.my.salesforce.com"
CONSUMER_KEY = "3MVG9-test-consumer-key"
CONSUMER_SECRET = "test-consumer-secret-5b9e"


def configure_credentials(config, my_domain_url=MY_DOMAIN_URL, consumer_key=CONSUMER_KEY, consumer_secret=CONSUMER_SECRET):
    config.my_domain_url = my_domain_url
    config.consumer_key = consumer_key
    config.consumer_secret = encrypt_secret(consumer_secret)
    config.save()


def configure_live_credentials(config):
    configure_credentials(config, settings.SF_DOMAIN, settings.SF_CONSUMER_KEY, settings.SF_CONSUMER_SECRET)


class SalesforceViewTests(DataMappingBaseTestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.api_view = LabelInventoryViewSet()
        self.user = User.objects.create_superuser(**user_details)
        self.org, self.org_user, _ = create_organization(self.user)
        self.column_factory = FakeColumnFactory(organization=self.org)
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        self.property_view_factory = FakePropertyViewFactory(organization=self.org)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))
        self.column_list_factory = FakeColumnListProfileFactory(organization=self.org)
        self.client.login(**user_details)

        # setup labels
        self.ind_label = Label.objects.create(name="Indication Label", super_organization=self.org)
        self.violation_label = Label.objects.create(name="Violation Label", super_organization=self.org)
        self.compliance_label = Label.objects.create(name="Compliance Label", super_organization=self.org)

        # setup some columns
        self.benchmark_col, _ = Column.objects.get_or_create(
            table_name="PropertyState",
            column_name="Salesforce Benchmark ID",
            organization=self.org,
            is_extra_data=True,
        )
        self.sqft_col, _ = Column.objects.get_or_create(
            table_name="PropertyState",
            column_name="Property GFA - Calculated (Buildings and Parking) (ft2)",
            organization=self.org,
            is_extra_data=True,
        )
        self.site_eui_col, _ = Column.objects.get_or_create(
            table_name="PropertyState",
            column_name="site_eui",
            organization=self.org,
            display_name="Site EUI",
            column_description="Site EUI",
            is_extra_data=False,
            data_type="eui",
        )

        self.sf_config = SalesforceConfig.objects.create(
            organization=self.org,
            compliance_label=self.compliance_label,
            indication_label=self.ind_label,
            violation_label=self.violation_label,
            seed_benchmark_id_column=self.benchmark_col,
            unique_benchmark_id_fieldname="Salesforce_Benchmark_ID__c",
            status_fieldname="Status__c",
        )

        # test saving salesforce mappings / CRUD
        self.mapping_sqft = SalesforceMapping.objects.create(
            salesforce_fieldname="Benchmark_Square_Footage__c",
            column=self.sqft_col,
            organization=self.org,
        )

        self.mapping_site_eui = SalesforceMapping.objects.create(
            salesforce_fieldname="Site_EUI_kBtu_ft2__c",
            column=self.site_eui_col,
            organization=self.org,
        )

    def test_update_at_hour_constraint(self):
        constraint_name = "salesforce_update_at_hour_range"
        self.sf_config.update_at_hour = 25
        with transaction.atomic(), self.assertRaisesMessage(IntegrityError, constraint_name):
            self.sf_config.save()

    def test_update_at_minute_constraint(self):
        constraint_name = "salesforce_update_at_minute_range"
        self.sf_config.update_at_minute = 62
        with transaction.atomic(), self.assertRaisesMessage(IntegrityError, constraint_name):
            self.sf_config.save()

    def test_save_salesforce_config(self):
        # use new org b/c can only have 1 config record on an org
        temp_org, _, _ = create_organization(self.user)

        ind_label = Label.objects.create(name="Indication Label", super_organization=temp_org)
        violation_label = Label.objects.create(name="Violation Label", super_organization=temp_org)
        compliance_label = Label.objects.create(name="Compliance Label", super_organization=temp_org)

        status_fieldname = "Status__Yay__c"

        payload_data = {
            "indication_label": ind_label.id,
            "violation_label": violation_label.id,
            "compliance_label": compliance_label.id,
            "unique_benchmark_id_fieldname": "Salesforce_Benchmark_ID__c",
            "status_fieldname": status_fieldname,
        }

        response = self.client.post(
            reverse("api:v3:salesforce_configs-list") + "?organization_id=" + str(temp_org.id),
            data=json.dumps(payload_data),
            content_type="application/json",
        )
        data = json.loads(response.content)
        self.assertEqual(data["status"], "success")

        tmp_sf_config = SalesforceConfig.objects.get(pk=data["salesforce_config"]["id"])
        self.assertTrue(isinstance(tmp_sf_config, SalesforceConfig))
        self.assertEqual(tmp_sf_config.status_fieldname, status_fieldname)

        # test editing salesforce configs
        tmp_contact_rec_type = "testing_editing"
        tmp_sf_config.contact_rec_type = tmp_contact_rec_type
        tmp_sf_config.save()

        self.assertEqual(tmp_sf_config.contact_rec_type, tmp_contact_rec_type)

    def test_salesforce_config_consumer_secret_is_write_only_and_encrypted(self):
        # use new org b/c can only have 1 config record on an org
        temp_org, _, _ = create_organization(self.user)
        list_url = reverse("api:v3:salesforce_configs-list") + f"?organization_id={temp_org.id}"
        payload = {
            "my_domain_url": MY_DOMAIN_URL,
            "consumer_key": f" {CONSUMER_KEY} ",
            "consumer_secret": f" {CONSUMER_SECRET} ",
            "status_fieldname": "Status__c",
        }

        response = self.client.post(list_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 200, response.content
        config_data = response.json()["salesforce_config"]
        # the secret is trimmed, encrypted, and never returned
        assert "consumer_secret" not in config_data
        assert config_data["consumer_secret_configured"] is True
        assert config_data["my_domain_url"] == MY_DOMAIN_URL
        assert config_data["consumer_key"] == CONSUMER_KEY
        config = SalesforceConfig.objects.get(pk=config_data["id"])
        stored_secret = config.consumer_secret
        assert is_encrypted(stored_secret)
        assert CONSUMER_SECRET not in stored_secret
        assert decrypt_secret(stored_secret) == CONSUMER_SECRET
        # the consumer key is stored in plaintext, like other client identifiers
        assert config.consumer_key == CONSUMER_KEY
        assert retrieve_connection_params(temp_org.id) == {
            "my_domain_url": MY_DOMAIN_URL,
            "consumer_key": CONSUMER_KEY,
            "consumer_secret": CONSUMER_SECRET,
        }

        detail_url = reverse("api:v3:salesforce_configs-detail", args=[config.id]) + f"?organization_id={temp_org.id}"
        responses = [response, self.client.get(list_url), self.client.get(detail_url)]
        for listed in [self.client.get(list_url).json()["salesforce_configs"][0], self.client.get(detail_url).json()["salesforce_config"]]:
            assert "consumer_secret" not in listed
            assert listed["consumer_secret_configured"] is True

        def update(payload):
            response = self.client.put(detail_url, data=json.dumps(payload), content_type="application/json")
            config.refresh_from_db()
            responses.append(response)
            return response

        # omitting the secret, or submitting a blank or null one (the form's empty input), keeps the stored value
        for payload in [{"status_fieldname": "Changed__c"}, {"consumer_secret": ""}, {"consumer_secret": "   "}, {"consumer_secret": None}]:
            with self.subTest(payload=payload):
                response = update(payload)
                assert response.status_code == 200, response.content
                assert response.json()["salesforce_config"]["consumer_secret_configured"] is True
                assert config.consumer_secret == stored_secret
        # so does saving the whole form as it was returned (with the same My Domain URL and consumer key)
        form = self.client.get(detail_url).json()["salesforce_config"]
        assert update({**form, "consumer_secret": ""}).status_code == 200
        assert config.consumer_secret == stored_secret
        assert config.status_fieldname == "Changed__c"

        # a new secret replaces (rotates) it
        response = update({"consumer_secret": "rotated-secret"})
        assert response.status_code == 200
        assert "consumer_secret" not in response.json()["salesforce_config"]
        assert decrypt_secret(config.consumer_secret) == "rotated-secret"

        # secrets are validated in plaintext
        assert update({"consumer_secret": "x" * 128}).status_code == 200
        assert decrypt_secret(config.consumer_secret) == "x" * 128
        assert update({"consumer_secret": "x" * 129}).status_code == 400
        assert decrypt_secret(config.consumer_secret) == "x" * 128

        # no response includes a secret
        for response in responses:
            for secret in (CONSUMER_SECRET, "rotated-secret", "x" * 128):
                assert secret not in response.content.decode()

    def test_salesforce_config_my_domain_url_is_validated(self):
        temp_org, _, _ = create_organization(self.user)
        list_url = reverse("api:v3:salesforce_configs-list") + f"?organization_id={temp_org.id}"

        # invalid URLs are rejected without saving anything (including the secret)
        for my_domain_url in ["https://login.salesforce.com", "http://example.my.salesforce.com", "https://evil.example.com", "test"]:
            with self.subTest(my_domain_url=my_domain_url):
                payload = {"my_domain_url": my_domain_url, "consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET}
                response = self.client.post(list_url, data=json.dumps(payload), content_type="application/json")
                assert response.status_code == 400
                assert "Enter your Salesforce My Domain URL" in response.json()["errors"]["my_domain_url"][0]
                assert CONSUMER_SECRET not in response.content.decode()
                assert not SalesforceConfig.objects.filter(organization=temp_org).exists()

        # the host shown in Salesforce Setup is saved as the canonical URL
        payload = {"my_domain_url": " Example--Sandbox.sandbox.my.salesforce.com/ ", "status_fieldname": "Status__c"}
        response = self.client.post(list_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 200, response.content
        config_data = response.json()["salesforce_config"]
        assert config_data["my_domain_url"] == SANDBOX_MY_DOMAIN_URL
        assert config_data["consumer_secret_configured"] is False
        config = SalesforceConfig.objects.get(pk=config_data["id"])
        assert config.my_domain_url == SANDBOX_MY_DOMAIN_URL
        assert config.consumer_secret is None

        # an update with an invalid URL keeps the saved one
        detail_url = reverse("api:v3:salesforce_configs-detail", args=[config.id]) + f"?organization_id={temp_org.id}"
        response = self.client.put(
            detail_url, data=json.dumps({"my_domain_url": "https://example.lightning.force.com"}), content_type="application/json"
        )
        assert response.status_code == 400
        assert "not a My Domain URL" in response.json()["errors"]["my_domain_url"][0]
        config.refresh_from_db()
        assert config.my_domain_url == SANDBOX_MY_DOMAIN_URL

        # the legacy fields are ignored, never stored
        payload = {"username": "user@example.com", "password": "password", "security_token": "token", "url": "https://x", "domain": "test"}
        response = self.client.put(detail_url, data=json.dumps(payload), content_type="application/json")
        assert response.status_code == 200
        assert not {"username", "password", "security_token", "url", "domain"} & set(response.json()["salesforce_config"])

    def test_consumer_secret_is_bound_to_my_domain_url_and_consumer_key(self):
        configure_credentials(self.sf_config)
        stored_secret = self.sf_config.consumer_secret
        detail_url = reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.id}"

        def update(payload):
            response = self.client.put(detail_url, data=json.dumps(payload), content_type="application/json")
            self.sf_config.refresh_from_db()
            return response

        # the stored secret is never sent to another My Domain or with another key: changing either requires the secret
        for payload in [
            {"my_domain_url": SANDBOX_MY_DOMAIN_URL},
            {"consumer_key": "another-key"},
            {"my_domain_url": SANDBOX_MY_DOMAIN_URL, "consumer_secret": ""},
        ]:
            with self.subTest(payload=payload):
                response = update(payload)
                assert response.status_code == 400
                assert response.json()["errors"]["consumer_secret"] == [
                    "Enter the consumer secret again to change the Salesforce My Domain URL or consumer key."
                ]
                assert (self.sf_config.my_domain_url, self.sf_config.consumer_key) == (MY_DOMAIN_URL, CONSUMER_KEY)
                assert self.sf_config.consumer_secret == stored_secret

        # submitting the same values (in any form) isn't a change
        assert update({"my_domain_url": "example.my.salesforce.com", "consumer_key": f" {CONSUMER_KEY}"}).status_code == 200
        assert self.sf_config.consumer_secret == stored_secret

        # with the secret, they can be changed
        response = update({"my_domain_url": SANDBOX_MY_DOMAIN_URL, "consumer_key": "another-key", "consumer_secret": "another-secret"})
        assert response.status_code == 200, response.content
        assert (self.sf_config.my_domain_url, self.sf_config.consumer_key) == (SANDBOX_MY_DOMAIN_URL, "another-key")
        assert decrypt_secret(self.sf_config.consumer_secret) == "another-secret"

        # clearing the URL or key clears the secret
        for field in ("my_domain_url", "consumer_key"):
            with self.subTest(field=field):
                configure_credentials(self.sf_config)
                response = update({field: ""})
                assert response.status_code == 200
                assert response.json()["salesforce_config"]["consumer_secret_configured"] is False
                assert getattr(self.sf_config, field) is None
                assert self.sf_config.consumer_secret is None

        # without a stored secret, the URL and key can be changed freely
        response = update({"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY})
        assert response.status_code == 200
        assert (self.sf_config.my_domain_url, self.sf_config.consumer_key, self.sf_config.consumer_secret) == (
            MY_DOMAIN_URL,
            CONSUMER_KEY,
            None,
        )

    def test_undecryptable_consumer_secret(self):
        with override_settings(SECRET_KEY="another-secret-key"):
            undecryptable_secret = encrypt_secret(CONSUMER_SECRET)
        configure_credentials(self.sf_config)
        SalesforceConfig.objects.filter(pk=self.sf_config.pk).update(consumer_secret=undecryptable_secret)
        detail_url = reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.id}"

        # it counts as not configured, so it is never sent and the UI asks for it again
        response = self.client.get(detail_url)
        assert response.json()["salesforce_config"]["consumer_secret_configured"] is False
        assert retrieve_connection_params(self.org.id)["consumer_secret"] == ""
        with patch("seed.utils.salesforce.SalesforceClient") as client_class:
            status, message = update_salesforce_property(self.org.id, 1)
        assert not status
        assert "Missing: consumer secret." in message
        client_class.assert_not_called()

        # saving other changes keeps it (`reencrypt_credentials` can still re-encrypt it with the old key)
        assert (
            self.client.put(
                detail_url, data=json.dumps({"consumer_secret": "", "status_fieldname": "X__c"}), content_type="application/json"
            ).status_code
            == 200
        )
        self.sf_config.refresh_from_db()
        assert self.sf_config.consumer_secret == undecryptable_secret

        # entering it again replaces it
        assert (
            self.client.put(detail_url, data=json.dumps({"consumer_secret": CONSUMER_SECRET}), content_type="application/json").status_code
            == 200
        )
        assert retrieve_connection_params(self.org.id)["consumer_secret"] == CONSUMER_SECRET

    def test_save_salesforce_mapping(self):
        # test saving salesforce mappings

        self.energystar_col, _ = Column.objects.get_or_create(
            table_name="PropertyState", column_name="ENERGY STAR Score", organization=self.org, is_extra_data=True
        )

        # create new mapping
        payload_data = {"salesforce_fieldname": "ENERGY_STAR_Score__c", "column": self.site_eui_col.id}
        response = self.client.post(
            reverse("api:v3:salesforce_mappings-list") + "?organization_id=" + str(self.org.id),
            data=json.dumps(payload_data),
            content_type="application/json",
        )
        data = json.loads(response.content)
        self.assertEqual(data["status"], "success")

        self.mapping_energystar = SalesforceMapping.objects.filter(salesforce_fieldname="ENERGY_STAR_Score__c").first()

        # Edit salesforce mappings
        new_data = {"salesforce_fieldname": "the_new_field__c"}
        url = reverse("api:v3:salesforce_mappings-detail", args=[self.mapping_energystar.pk]) + f"?organization_id={self.org.pk}"
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        data = json.loads(response.content)
        self.assertEqual(data["status"], "success")

        mapping = SalesforceMapping.objects.get(pk=self.mapping_energystar.pk)
        self.assertEqual(mapping.salesforce_fieldname, new_data["salesforce_fieldname"])

        # TODO: use view to delete
        self.client.delete(url, content_type="application/json")

        # catch exception here
        with pytest.raises(SalesforceMapping.DoesNotExist):
            SalesforceMapping.objects.get(pk=self.mapping_energystar.pk)

    def post_connection_test(self, salesforce_config, org=None):
        url = reverse("api:v3:salesforce_configs-salesforce-connection") + f"?organization_id={(org or self.org).id}"
        return self.client.post(url, data=json.dumps({"salesforce_config": salesforce_config}), content_type="application/json")

    def test_salesforce_connection_fails(self):
        # test the error when connecting to salesforce without credentials
        self.org.salesforce_enabled = True
        self.org.save()

        with patch("seed.utils.salesforce.SalesforceClient") as client_class:
            response = self.post_connection_test({"my_domain_url": None, "consumer_key": None, "consumer_secret": None})
            data = response.json()

            self.assertEqual(response.status_code, 400)
            self.assertEqual(data["status"], "error")
            self.assertIn(CREDENTIALS_NOT_CONFIGURED_MESSAGE, data["message"])
            self.assertIn("Missing: My Domain URL, consumer key, consumer secret.", data["message"])

            # an invalid My Domain URL is rejected before any request
            response = self.post_connection_test(
                {"my_domain_url": "https://login.salesforce.com", "consumer_key": "k", "consumer_secret": "s"}
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("Invalid Salesforce My Domain URL.", response.json()["message"])

            # malformed requests
            for body in [{}, {"salesforce_config": "x"}, {"salesforce_config": {"consumer_key": 123}}]:
                with self.subTest(body=body):
                    url = reverse("api:v3:salesforce_configs-salesforce-connection") + f"?organization_id={self.org.id}"
                    response = self.client.post(url, data=json.dumps(body), content_type="application/json")
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json()["status"], "error")
        client_class.assert_not_called()

    @patch("seed.utils.salesforce.SalesforceClient")
    def test_salesforce_connection_with_submitted_credentials(self, client_class):
        response = self.post_connection_test(
            {"my_domain_url": "example.my.salesforce.com/", "consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET}
        )

        assert response.status_code == 200
        assert response.json() == {"status": "success"}
        client_class.assert_called_once_with(
            connection_params={"consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET, "domain": "example.my"}
        )

        # authentication failures are sanitized
        client_class.reset_mock()
        client_class.side_effect = SalesforceAuthenticationFailed("invalid_client", "invalid client credentials")
        response = self.post_connection_test({"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY, "consumer_secret": "wrong"})
        assert response.status_code == 400
        assert response.json()["message"].startswith("Salesforce rejected the consumer key or consumer secret.")
        assert "wrong" not in response.json()["message"]

    @patch("seed.utils.salesforce.SalesforceClient")
    def test_salesforce_connection_with_stored_secret(self, client_class):
        configure_credentials(self.sf_config)

        # a blank secret tests the stored one, with the stored My Domain URL and consumer key
        response = self.post_connection_test(
            {"my_domain_url": "https://Example.my.salesforce.com/", "consumer_key": CONSUMER_KEY, "consumer_secret": ""}
        )
        assert response.status_code == 200, response.content
        client_class.assert_called_once_with(
            connection_params={"consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET, "domain": "example.my"}
        )

        # it is never sent to another My Domain or with another key
        client_class.reset_mock()
        for salesforce_config in [
            {"my_domain_url": SANDBOX_MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY},
            {"my_domain_url": MY_DOMAIN_URL, "consumer_key": "another-key", "consumer_secret": None},
        ]:
            with self.subTest(salesforce_config=salesforce_config):
                response = self.post_connection_test(salesforce_config)
                assert response.status_code == 400
                assert response.json()["message"] == "Enter the consumer secret to test a changed Salesforce My Domain URL or consumer key."
        response = self.post_connection_test({"my_domain_url": "https://evil.example.com", "consumer_key": CONSUMER_KEY})
        assert response.status_code == 400
        assert response.json()["message"].startswith("Invalid Salesforce My Domain URL.")
        client_class.assert_not_called()

        # nor used for another organization (whose owner the user also is)
        other_org, _, _ = create_organization(self.user, "other-organization")
        response = self.post_connection_test({"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY}, org=other_org)
        assert response.status_code == 400
        assert "Missing: consumer secret." in response.json()["message"]
        client_class.assert_not_called()

    @patch("seed.utils.salesforce.SalesforceClient")
    def test_salesforce_connection_only_logs_in_to_salesforce(self, client_class):
        credentials = {"consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET}

        # Action & Assertion - the credentials are only sent to a Salesforce My Domain, so other hosts, including the
        # generic login hosts and lookalikes, are refused before any request
        for my_domain_url in [
            "attacker.example/x?",
            "169.254.169.254#",
            "localhost:8000/",
            "evil.example\\",
            "mycompany.my",
            "test",
            "https://login.salesforce.com",
            "https://example.my.salesforce.com.evil.example",
            "https://evil.example@example.my.salesforce.com",
        ]:
            with self.subTest(my_domain_url=my_domain_url):
                response = self.post_connection_test({**credentials, "my_domain_url": my_domain_url})
                assert response.status_code == 400
                assert response.json()["message"].startswith("Invalid Salesforce My Domain URL.")
        client_class.assert_not_called()

        # Action & Assertion - a My Domain URL is passed on as the domain that simple-salesforce logs in to
        for my_domain_url, expected_domain in [
            (" https://Example.my.salesforce.com/ ", "example.my"),
            ("example--sandbox.sandbox.my.salesforce.com", "example--sandbox.sandbox.my"),
        ]:
            with self.subTest(my_domain_url=my_domain_url):
                client_class.reset_mock()
                response = self.post_connection_test({**credentials, "my_domain_url": my_domain_url})
                assert response.status_code == 200
                assert client_class.call_args.kwargs["connection_params"]["domain"] == expected_domain

    @skipUnless(HAS_LIVE_SALESFORCE_CREDENTIALS, "Salesforce integration credentials are not configured for this test environment")
    def test_salesforce_connection_success(self):
        # test salesforce connection

        # enable sf
        self.org.salesforce_enabled = True
        self.org.save()

        payload_data = {
            "salesforce_config": {
                "my_domain_url": settings.SF_DOMAIN,
                "consumer_key": settings.SF_CONSUMER_KEY,
                "consumer_secret": settings.SF_CONSUMER_SECRET,
            }
        }

        response = self.client.post(
            reverse("api:v3:salesforce_configs-salesforce-connection") + "?organization_id=" + str(self.org.id),
            data=json.dumps(payload_data),
            content_type="application/json",
        )
        data = json.loads(response.content)

        self.assertEqual(data["status"], "success")

    @skipUnless(HAS_LIVE_SALESFORCE_CREDENTIALS, "Salesforce integration credentials are not configured for this test environment")
    def test_pushing_salesforce_benchmark(self):
        state = self.property_state_factory.get_property_state()

        # this ID should be valid for the test salesforce sandbox
        state.extra_data["Salesforce Benchmark ID"] = "a01Ea00000VqqMf"
        # add other Instance specific mappings for testing
        state.extra_data["Property GFA - Calculated (Buildings and Parking) (ft2)"] = state.gross_floor_area
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # pdata = PropertyViewSerializer(view).data
        # print(f" view data: {pdata}")

        # enable sf
        configure_live_credentials(self.sf_config)

        status, _message = update_salesforce_property(self.org.id, view.id)

        self.assertEqual(status, True)

    @patch("seed.utils.salesforce.check_salesforce_connection")
    def test_benchmark_lookup_with_unique_id_success(self, mock_check_connection):
        """Test successful benchmark lookup using unique_benchmark_id_fieldname"""
        # Setup mocks
        mock_client = Mock()
        mock_check_connection.return_value = (True, None, mock_client)

        # Mock successful benchmark lookup
        mock_benchmark_record = {"Id": "a01Ea00000VqqMf", "Name": "Test Benchmark"}
        mock_client.get_benchmark_by_custom_id.return_value = mock_benchmark_record
        mock_client.update_benchmark.return_value = None

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "CUSTOM_BENCHMARK_001"
        state.extra_data["Property GFA - Calculated (Buildings and Parking) (ft2)"] = state.gross_floor_area
        state.site_eui = 50.0
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings with unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = "Custom_Benchmark_ID__c"
        self.sf_config.save()

        # Test the function
        status, _message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertTrue(status)
        mock_client.get_benchmark_by_custom_id.assert_called_once_with("Custom_Benchmark_ID__c", "CUSTOM_BENCHMARK_001")
        mock_client.update_benchmark.assert_called_once_with(
            "a01Ea00000VqqMf", Status__c="Compliance Label", Benchmark_Square_Footage__c=state.gross_floor_area, Site_EUI_kBtu_ft2__c=50.0
        )

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_lookup_with_unique_id_not_found(self, mock_client_class, mock_check_connection):
        """Test benchmark lookup failure when benchmark not found in Salesforce"""
        # Setup mocks
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)

        # Mock failed benchmark lookup (returns None)
        mock_client.get_benchmark_by_custom_id.return_value = None

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "NONEXISTENT_BENCHMARK"
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings with unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = "Custom_Benchmark_ID__c"
        self.sf_config.save()

        # Test the function
        status, message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertFalse(status)
        self.assertIn("benchmark not found in Salesforce", message)
        self.assertIn("NONEXISTENT_BENCHMARK", message)
        mock_client.get_benchmark_by_custom_id.assert_called_once_with("Custom_Benchmark_ID__c", "NONEXISTENT_BENCHMARK")
        mock_client.update_benchmark.assert_not_called()

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_lookup_with_unique_id_invalid_response(self, mock_client_class, mock_check_connection):
        """Test benchmark lookup failure when response is invalid (missing Id)"""
        # Setup mocks
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)

        # Mock invalid benchmark lookup response (missing 'Id' field)
        mock_client.get_benchmark_by_custom_id.return_value = {"Name": "Test Benchmark"}

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "INVALID_RESPONSE_BENCHMARK"
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings with unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = "Custom_Benchmark_ID__c"
        self.sf_config.save()

        # Test the function
        status, message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertFalse(status)
        self.assertIn("benchmark not found in Salesforce", message)
        self.assertIn("INVALID_RESPONSE_BENCHMARK", message)
        mock_client.get_benchmark_by_custom_id.assert_called_once_with("Custom_Benchmark_ID__c", "INVALID_RESPONSE_BENCHMARK")
        mock_client.update_benchmark.assert_not_called()

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_lookup_fallback_to_direct_id(self, mock_client_class, mock_check_connection):
        """Test fallback behavior when unique_benchmark_id_fieldname is not configured"""
        # Setup mocks
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)

        # Should not call get_benchmark_by_custom_id in fallback mode
        mock_client.update_benchmark.return_value = None

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "a01Ea00000VqqMf"  # Direct Salesforce ID
        state.extra_data["Property GFA - Calculated (Buildings and Parking) (ft2)"] = state.gross_floor_area
        state.site_eui = 75.0
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings WITHOUT unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = None
        self.sf_config.save()

        # Test the function
        status, _message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertTrue(status)
        mock_client.get_benchmark_by_custom_id.assert_not_called()  # Should not be called in fallback mode
        mock_client.update_benchmark.assert_called_once_with(
            "a01Ea00000VqqMf",  # Direct ID used
            Status__c="Compliance Label",
            Benchmark_Square_Footage__c=state.gross_floor_area,
            Site_EUI_kBtu_ft2__c=75.0,
        )

    @override_settings(SEED_SALESFORCE_ENABLED=True)
    def test_connection_refuses_redirects(self):
        def connect(client, connection_params=None, connection_config_filepath=None):
            client.session = requests.Session()
            client.connection = Mock()

        with patch.object(SalesforceClient, "__init__", connect):
            connected, _message, client = check_salesforce_connection(
                {"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY, "consumer_secret": CONSUMER_SECRET}
            )

        # Salesforce's APIs don't redirect, so a redirect to another host isn't followed
        assert connected
        assert client.session.max_redirects == 0

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_lookup_with_empty_string_fieldname(self, mock_client_class, mock_check_connection):
        """Test fallback behavior when unique_benchmark_id_fieldname is empty string"""
        # Setup mocks
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)

        mock_client.update_benchmark.return_value = None

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "a01Ea00000VqqMf"
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings with empty unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = ""
        self.sf_config.save()

        # Test the function
        status, _message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertTrue(status)
        mock_client.get_benchmark_by_custom_id.assert_not_called()
        mock_client.update_benchmark.assert_called_once_with(
            "a01Ea00000VqqMf", Status__c="Compliance Label", Benchmark_Square_Footage__c=None, Site_EUI_kBtu_ft2__c=state.site_eui
        )

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_fallback_refuses_ids_that_are_not_salesforce_ids(self, mock_client_class, mock_check_connection):
        """The fallback puts the property's benchmark ID, which members can edit, into the API path"""
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)
        self.sf_config.unique_benchmark_id_fieldname = None
        self.sf_config.save()

        # Salesforce decodes "%2F" before it resolves "..", so quoting doesn't help
        for benchmark_id in ("..%2F..%2Fcomposite%2Fsobjects", "../../limits", "a01Ea00000VqqMfX"):
            state = self.property_state_factory.get_property_state()
            state.extra_data["Salesforce Benchmark ID"] = benchmark_id
            state.save()
            view = PropertyView.objects.create(property=self.property_factory.get_property(), cycle=self.cycle, state=state)
            self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
            self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

            status, message = update_salesforce_property(self.org.id, view.id)

            self.assertFalse(status)
            self.assertEqual(
                message, f"Property View {view.id} / Benchmark ID {benchmark_id} : not a Salesforce record ID. Benchmark not updated."
            )
        mock_client.update_benchmark.assert_not_called()

    @patch("seed.utils.salesforce.check_salesforce_connection")
    @patch("seed_salesforce.salesforce_client.SalesforceClient")
    def test_benchmark_lookup_exception_handling(self, mock_client_class, mock_check_connection):
        """Test exception handling during benchmark lookup"""
        # Setup mocks
        mock_client = Mock()
        mock_client_class.return_value = mock_client
        mock_check_connection.return_value = (True, None, mock_client)

        # Mock exception during benchmark lookup
        mock_client.get_benchmark_by_custom_id.side_effect = Exception("Salesforce API Error")

        # Setup test data
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "ERROR_BENCHMARK"
        state.save()

        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)

        # Add required labels
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
        self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

        # Configure Salesforce settings with unique_benchmark_id_fieldname
        self.sf_config.unique_benchmark_id_fieldname = "Custom_Benchmark_ID__c"
        self.sf_config.save()

        # Test the function
        status, message = update_salesforce_property(self.org.id, view.id)

        # Assertions
        self.assertFalse(status)
        self.assertIn("An exception of type Exception occurred", message)
        self.assertIn("Salesforce API Error", message)
        mock_client.get_benchmark_by_custom_id.assert_called_once_with("Custom_Benchmark_ID__c", "ERROR_BENCHMARK")
        mock_client.update_benchmark.assert_not_called()

    def test_multiple_salesforce_configs_illegal(self):
        """test that you can't have 2 salesforce_configs records per org
        (catch error)
        """

        # we already have a config saved to this org, try to save another
        with transaction.atomic(), pytest.raises(IntegrityError):
            SalesforceConfig.objects.create(
                organization=self.org,
                status_fieldname="Status__c",
            )

    @patch("seed.utils.salesforce.check_salesforce_connection")
    def test_malformed_benchmark_request_details_are_logged(self, mock_check_connection):
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "ERROR_BENCHMARK"
        state.save()
        property = self.property_factory.get_property()
        view = PropertyView.objects.create(property=property, cycle=self.cycle, state=state)
        view.labels.add(self.ind_label, self.compliance_label)

        error = SalesforceMalformedRequest(
            "https://example.salesforce.com/services/data/v60.0/sobjects/Benchmark__c",
            400,
            "Benchmark__c",
            b'[{"errorCode": "INVALID_FIELD", "message": "Unknown field Example__c"}]',
        )
        for operation in ("get_benchmark_by_custom_id", "update_benchmark"):
            with self.subTest(operation=operation):
                mock_client = Mock()
                mock_client.get_benchmark_by_custom_id.return_value = {"Id": "a01Ea00000VqqMf"}
                getattr(mock_client, operation).side_effect = error
                mock_check_connection.return_value = (True, None, mock_client)

                with self.assertLogs("seed.utils.salesforce", level="ERROR") as logs:
                    status, message = update_salesforce_property(self.org.id, view.id)

                self.assertFalse(status)
                self.assertIn(str(error), message)
                self.assertNotIn("{content}", message)
                self.assertIn(f"Property View {view.id}", message)
                log = logs.records[0]
                self.assertIn(f"organization_id={self.org.id}", log.getMessage())
                self.assertIn(f"property_view_id={view.id}", log.getMessage())
                self.assertIn("benchmark_id=ERROR_BENCHMARK", log.getMessage())
                self.assertIn("status=400", log.getMessage())
                self.assertIn(f"SalesforceMalformedRequest: {error}", logs.output[0])
                # the traceback isn't logged: the Salesforce client's frames (which Sentry captures) hold the access token
                self.assertFalse(log.exc_info)
                self.assertNotIn("Traceback (most recent call last)", logs.output[0])
                if operation == "get_benchmark_by_custom_id":
                    mock_client.update_benchmark.assert_not_called()

    @patch("seed.views.v3.properties.update_salesforce_properties")
    def test_unexpected_salesforce_request_details_are_logged(self, mock_update):
        view = self.property_view_factory.get_property_view()
        error = SalesforceMalformedRequest(
            "https://example.salesforce.com/services/data/v60.0/query/",
            400,
            "Benchmark__c",
            b'[{"errorCode": "INVALID_FIELD", "message": "Unknown field Example__c"}]',
        )
        mock_update.side_effect = error
        url = reverse("api:v3:properties-update-salesforce") + f"?organization_id={self.org.id}"

        with self.assertLogs("seed.views.v3.properties", level="ERROR") as logs:
            response = self.client.post(url, {"property_view_ids": [view.id]}, content_type="application/json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "error")
        self.assertIn(str(error), response.json()["message"])
        self.assertIs(logs.records[0].exc_info[1], error)
        self.assertIn(f"organization_id={self.org.id}", logs.records[0].getMessage())
        self.assertIn(str(error), logs.output[0])

    def test_no_sync_when_disabled(self):
        """
        test that auto sync does not run when salesforce functionality is disabled
        """

        # disable sf
        self.org.salesforce_enabled = False
        self.org.save()

        response = self.client.post(
            reverse("api:v3:salesforce_configs-sync") + "?organization_id=" + str(self.org.id), data={}, content_type="application/json"
        )
        data = json.loads(response.content)

        self.assertEqual(data["status"], "error")
        self.assertIn("Salesforce Workflow is not enabled", data["message"][0])

    def add_syncable_property(self):
        state = self.property_state_factory.get_property_state()
        state.extra_data["Salesforce Benchmark ID"] = "a01Ea00000VqqMf"
        state.save()
        view = PropertyView.objects.create(property=self.property_factory.get_property(), cycle=self.cycle, state=state)
        view.labels.add(self.ind_label, self.compliance_label)
        return view

    @patch("seed.tasks.send_salesforce_error_log")
    @patch("seed.utils.salesforce.SalesforceClient")
    def test_no_authentication_until_credentials_are_configured(self, client_class, send_error_log):
        """
        After the upgrade to OAuth, configurations have no credentials: syncing reports it without authenticating, and the
        scheduled sync is skipped without emailing errors, but the schedule is kept so that it resumes once they are entered
        """
        self.org.salesforce_enabled = True
        self.org.save()
        view = self.add_syncable_property()
        last_update_date = datetime(2020, 1, 1, tzinfo=get_current_timezone())
        self.sf_config.last_update_date = last_update_date
        self.sf_config.save()
        schedule_url = (
            reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.id}&timezone=UTC"
        )
        response = self.client.put(schedule_url, json.dumps({"update_at_hour": 4, "update_at_minute": 30}), content_type="application/json")
        assert response.status_code == 200
        task = PeriodicTask.objects.get(name=f"salesforce_sync_org-{self.org.id}")

        for params in [{}, {"my_domain_url": MY_DOMAIN_URL, "consumer_key": CONSUMER_KEY, "consumer_secret": ""}]:
            with self.subTest(params=params):
                if params:
                    configure_credentials(self.sf_config, **params)

                # manual sync (organization settings)
                response = self.client.post(
                    reverse("api:v3:salesforce_configs-sync") + f"?organization_id={self.org.id}", data={}, content_type="application/json"
                )
                assert response.status_code == 400
                assert response.json()["message"] == [CREDENTIALS_NOT_CONFIGURED_MESSAGE]

                # manual sync (inventory)
                url = reverse("api:v3:properties-update-salesforce") + f"?organization_id={self.org.id}"
                response = self.client.post(url, {"property_view_ids": [view.id]}, content_type="application/json")
                assert response.status_code == 400
                assert CREDENTIALS_NOT_CONFIGURED_MESSAGE in response.json()["message"][0]

                # scheduled sync
                sync_salesforce(self.org.id)
                send_error_log.assert_not_called()

        client_class.assert_not_called()
        task.refresh_from_db()
        assert task.enabled
        self.sf_config.refresh_from_db()
        assert self.sf_config.last_update_date == last_update_date

        # once the credentials are entered, the scheduled sync runs (and reports failures by email)
        configure_credentials(self.sf_config)
        client_class.side_effect = SalesforceAuthenticationFailed("invalid_client", "invalid client credentials")
        sync_salesforce(self.org.id)
        client_class.assert_called_once()
        send_error_log.assert_called_once()
        messages = send_error_log.call_args.args[1]
        assert messages[0].startswith("Salesforce rejected the consumer key or consumer secret.")

        # and a successful sync records the new date
        client_class.reset_mock(side_effect=True)
        client_class.return_value.get_benchmark_by_custom_id.return_value = {"Id": "a01Ea00000VqqMf"}
        send_error_log.reset_mock()
        sync_salesforce(self.org.id)
        send_error_log.assert_not_called()
        client_class.return_value.update_benchmark.assert_called_once()
        self.sf_config.refresh_from_db()
        assert self.sf_config.last_update_date > last_update_date

    @patch("seed.utils.salesforce.check_salesforce_connection")
    def test_failed_reauthentication_is_sanitized(self, mock_check_connection):
        """
        When the access token expires during a sync and authenticating again fails, the error is sanitized like a failed
        connection (it can hold an arbitrary response from the token endpoint), including when seed-salesforce wraps it
        """

        def wrapped(error):
            # like seed-salesforce's `get_benchmark_by_id`
            try:
                raise error
            except BaseException:
                try:
                    raise RuntimeError("Error retrieving benchmark by ID")
                except RuntimeError as wrapper:
                    return wrapper

        outage = SalesforceAuthenticationFailed(503, "<html><title>Maintenance</title></html>")
        rejected = SalesforceAuthenticationFailed("invalid_client", "invalid client credentials")
        cases = [
            (rejected, "Salesforce rejected the consumer key or consumer secret."),
            (outage, "Salesforce is unavailable (HTTP 503). Try again later."),
            (wrapped(outage), "Salesforce is unavailable (HTTP 503). Try again later."),
            (requests.ConnectionError("unreachable"), "Could not connect to Salesforce (ConnectionError). Try again later."),
            (wrapped(requests.ReadTimeout("timed out")), "Salesforce did not respond. Try again later."),
        ]
        view = self.add_syncable_property()
        for error, expected in cases:
            for operation in ("get_benchmark_by_custom_id", "update_benchmark"):
                with self.subTest(error=repr(error), operation=operation):
                    mock_client = Mock()
                    mock_client.get_benchmark_by_custom_id.return_value = {"Id": "a01Ea00000VqqMf"}
                    getattr(mock_client, operation).side_effect = error
                    mock_check_connection.return_value = (True, None, mock_client)

                    with self.assertLogs("seed.utils.salesforce", level="ERROR") as logs:
                        status, message = update_salesforce_property(self.org.id, view.id)

                    assert not status
                    assert message.startswith(f"Property View {view.id} / Benchmark ID a01Ea00000VqqMf : An exception of type")
                    assert expected in message
                    assert expected in logs.output[0]
                    for text in (message, logs.output[0]):
                        assert "<html>" not in text
                        assert "Traceback" not in text
                    assert not logs.records[0].exc_info

        # so are errors when finding or creating contacts and accounts
        self.sf_config.contact_email_column = self.site_eui_col
        self.sf_config.contact_name_column = self.site_eui_col
        self.sf_config.benchmark_contact_fieldname = "Contact__c"
        self.sf_config.default_contact_account_name = "Default Account"
        self.sf_config.save()
        view.state.site_eui = 42
        view.state.save()
        mock_client = Mock()
        mock_client.find_contact_by_email.side_effect = outage
        mock_check_connection.return_value = (True, None, mock_client)
        status, message = update_salesforce_property(self.org.id, view.id)
        assert not status
        assert (
            message
            == f"Error retrieving Salesforce Contact by email for property {view.id}: Salesforce is unavailable (HTTP 503). Try again later."
        )

    # TODO: test auto sync works and sets date


class SalesforceViewTestPermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()

        self.api_view = LabelInventoryViewSet()
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))
        self.column_list_factory = FakeColumnListProfileFactory(organization=self.org)
        self.login_as_root_member()

        # setup labels
        self.ind_label = Label.objects.create(name="Indication Label", super_organization=self.org)
        self.violation_label = Label.objects.create(name="Violation Label", super_organization=self.org)
        self.compliance_label = Label.objects.create(name="Compliance Label", super_organization=self.org)

        # setup some columns
        self.benchmark_col = Column.objects.create(
            table_name="PropertyState",
            column_name="Salesforce Benchmark ID",
            organization=self.org,
            is_extra_data=True,
        )

        self.another_col = Column.objects.create(
            table_name="PropertyState",
            column_name="Another Field",
            organization=self.org,
            is_extra_data=True,
        )

        self.sf_config = SalesforceConfig.objects.create(
            organization=self.org,
            compliance_label=self.compliance_label,
            indication_label=self.ind_label,
            violation_label=self.violation_label,
            seed_benchmark_id_column=self.benchmark_col,
            unique_benchmark_id_fieldname="Salesforce_Benchmark_ID__c",
            status_fieldname="Status__c",
        )

    def test_save_salesforce_config_perms(self):
        # use new org b/c can only have 1 config record on an org
        temp_org, _, _ = create_organization(self.root_owner_user)
        # add child  member to this new org
        temp_org.access_level_names = ["root", "child"]
        temp_child_level_instance = temp_org.add_new_access_level_instance(temp_org.root.id, "child")
        temp_org.add_member(self.child_member_user, temp_child_level_instance.pk, ROLE_MEMBER)
        temp_org.save()

        ind_label = Label.objects.create(name="Indication Label", super_organization=temp_org)
        violation_label = Label.objects.create(name="Violation Label", super_organization=temp_org)
        compliance_label = Label.objects.create(name="Compliance Label", super_organization=temp_org)

        status_fieldname = "Status__Yay__c"

        payload_data = {
            "indication_label": ind_label.id,
            "violation_label": violation_label.id,
            "compliance_label": compliance_label.id,
            "unique_benchmark_id_fieldname": "Salesforce_Benchmark_ID__c",
            "status_fieldname": status_fieldname,
        }

        # create
        url = reverse("api:v3:salesforce_configs-list") + "?organization_id=" + str(temp_org.id)
        # (child) member cannot (permission denied vs. not found)
        self.login_as_child_member()
        response = self.client.post(url, data=json.dumps(payload_data), content_type="application/json")
        assert response.status_code == 403

        self.login_as_root_owner()
        response = self.client.post(url, data=json.dumps(payload_data), content_type="application/json")
        assert response.status_code == 200
        data = json.loads(response.content)

        # get detail
        new_data = data["salesforce_config"]
        sf_id = data["salesforce_config"]["id"]
        url = reverse("api:v3:salesforce_configs-detail", args=[sf_id]) + f"?organization_id={temp_org.pk}"

        # child member cannot
        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200

        # edit
        new_data["status_fieldname"] = "A_new_fieldname__c"
        # child member cannot
        self.login_as_child_member()
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 200

    def test_save_salesforce_mapping_perms(self):
        # test saving salesforce mappings (root member only)
        self.energystar_col = Column.objects.create(
            table_name="PropertyState", column_name="ENERGY STAR Score", organization=self.org, is_extra_data=True
        )

        # create new mapping
        payload_data = {"salesforce_fieldname": "ENERGY_STAR_Score__c", "column": self.another_col.id}

        # child member cannot (permission denied)
        self.login_as_child_member()
        response = self.client.post(
            reverse("api:v3:salesforce_mappings-list") + "?organization_id=" + str(self.org.id),
            data=json.dumps(payload_data),
            content_type="application/json",
        )
        assert response.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.post(
            reverse("api:v3:salesforce_mappings-list") + "?organization_id=" + str(self.org.id),
            data=json.dumps(payload_data),
            content_type="application/json",
        )
        assert response.status_code == 200

        self.mapping_energystar = SalesforceMapping.objects.filter(salesforce_fieldname="ENERGY_STAR_Score__c").first()

        # Edit salesforce mappings
        new_data = {"salesforce_fieldname": "the_new_field__c"}
        url = reverse("api:v3:salesforce_mappings-detail", args=[self.mapping_energystar.pk]) + f"?organization_id={self.org.pk}"

        # child member cannot
        self.login_as_child_member()
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 200

        # Delete salesforce mapping
        # child member cannot
        self.login_as_child_member()
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 403

        # root owner can
        self.login_as_root_owner()
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 200

    def test_property_update_salesforce_perms(self):
        with patch("seed.views.v3.properties.update_salesforce_properties", return_value=(True, [])):
            state = self.property_state_factory.get_property_state()

            # this ID should be valid for the test salesforce sandbox
            state.extra_data["Salesforce Benchmark ID"] = "a01Ea00000VqqMf"
            # add other Instance specific mappings for testing
            state.extra_data["Property GFA - Calculated (Buildings and Parking) (ft2)"] = state.gross_floor_area
            state.save()

            prprty = self.property_factory.get_property()
            view = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

            self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.ind_label.id])
            self.api_view.add_labels(self.api_view.models["property"].objects.none(), "property", [view.id], [self.compliance_label.id])

            # enable sf
            configure_credentials(self.sf_config)

            url = reverse("api:v3:properties-update-salesforce") + f"?organization_id={self.org.pk}"
            params = json.dumps({"property_view_ids": [view.id]})

            # child member cannot update parent property
            self.login_as_child_member()
            resp = self.client.post(url, params, content_type="application/json")
            assert resp.status_code == 404

            # root member can
            self.login_as_root_member()
            resp = self.client.post(url, params, content_type="application/json")
            assert resp.status_code == 200

    def test_update_cannot_move_config_or_mapping_to_another_org(self):
        # the root owner is not a member of the other organization
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        mapping = SalesforceMapping.objects.create(salesforce_fieldname="Another_Field__c", column=self.another_col, organization=self.org)
        self.login_as_root_owner()

        # config
        url = reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.pk}"
        new_data = {"organization_id": other_org.id, "status_fieldname": "Moved__c", "update_at_hour": None, "update_at_minute": None}
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 200
        self.sf_config.refresh_from_db()
        assert self.sf_config.organization_id == self.org.id
        assert self.sf_config.status_fieldname == "Moved__c"

        # mapping
        url = reverse("api:v3:salesforce_mappings-detail", args=[mapping.id]) + f"?organization_id={self.org.pk}"
        new_data = {"organization_id": other_org.id, "salesforce_fieldname": "Moved__c"}
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 200
        mapping.refresh_from_db()
        assert mapping.organization_id == self.org.id
        assert mapping.salesforce_fieldname == "Moved__c"

    def test_config_rejects_labels_and_columns_outside_the_org(self):
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_col = Column.objects.create(table_name="PropertyState", column_name="Other Field", organization=other_org, is_extra_data=True)
        deleted_label = Label.objects.create(name="Deleted Label", super_organization=self.org)
        deleted_label_id = deleted_label.id
        deleted_label.delete()
        self.login_as_root_owner()
        url = reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.pk}"

        # a data admin column from another organization is rejected
        new_data = {"data_admin_email_column": other_col.id, "update_at_hour": None, "update_at_minute": None}
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 400
        assert response.json() == {
            "status": "error",
            "message": "The selected column for data_admin_email_column does not belong to this organization",
        }

        # a nonexistent label is rejected instead of raising
        new_data = {"compliance_label": deleted_label_id, "update_at_hour": None, "update_at_minute": None}
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 400
        assert response.json() == {"status": "error", "message": "the selected compliance label does not belong to this organization"}

        self.sf_config.refresh_from_db()
        assert self.sf_config.data_admin_email_column_id is None
        assert self.sf_config.compliance_label_id == self.compliance_label.id

        # columns and labels in the organization are accepted
        new_data = {"data_admin_email_column": self.another_col.id, "update_at_hour": None, "update_at_minute": None}
        response = self.client.put(url, json.dumps(new_data), content_type="application/json")
        assert response.status_code == 200
        self.sf_config.refresh_from_db()
        assert self.sf_config.data_admin_email_column_id == self.another_col.id

    def test_config_update_without_schedule_keeps_schedule(self):
        self.sf_config.update_at_hour = 1
        self.sf_config.update_at_minute = 2
        self.sf_config.save()
        self.login_as_root_owner()
        url = reverse("api:v3:salesforce_configs-detail", args=[self.sf_config.id]) + f"?organization_id={self.org.pk}"
        task_name = f"salesforce_sync_org-{self.org.id}"

        # omitting the sync time leaves it (and the scheduled task) unchanged
        response = self.client.put(url, json.dumps({"status_fieldname": "Changed__c"}), content_type="application/json")
        assert response.status_code == 200
        self.sf_config.refresh_from_db()
        assert self.sf_config.status_fieldname == "Changed__c"
        assert (self.sf_config.update_at_hour, self.sf_config.update_at_minute) == (1, 2)
        assert not PeriodicTask.objects.filter(name=task_name).exists()

        # changing only the hour reschedules the sync with the saved minute
        response = self.client.put(url + "&timezone=UTC", json.dumps({"update_at_hour": 5}), content_type="application/json")
        assert response.status_code == 200
        self.sf_config.refresh_from_db()
        assert (self.sf_config.update_at_hour, self.sf_config.update_at_minute) == (5, 2)
        crontab = PeriodicTask.objects.get(name=task_name).crontab
        assert (crontab.hour, crontab.minute) == ("5", "2")

    def test_mapping_rejects_column_outside_the_org(self):
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_col = Column.objects.create(table_name="PropertyState", column_name="Other Field", organization=other_org, is_extra_data=True)
        self.login_as_root_owner()
        list_url = reverse("api:v3:salesforce_mappings-list") + f"?organization_id={self.org.pk}"

        # create with another organization's column is rejected
        payload_data = {"salesforce_fieldname": "Other_Field__c", "column": other_col.id}
        response = self.client.post(list_url, json.dumps(payload_data), content_type="application/json")
        assert response.status_code == 400
        assert "column" in response.json()["errors"]
        assert not SalesforceMapping.objects.filter(column=other_col).exists()

        # create with the organization's column works
        payload_data = {"salesforce_fieldname": "Another_Field__c", "column": self.another_col.id}
        response = self.client.post(list_url, json.dumps(payload_data), content_type="application/json")
        assert response.status_code == 200
        mapping_id = response.json()["salesforce_mapping"]["id"]

        # update to another organization's column is rejected
        url = reverse("api:v3:salesforce_mappings-detail", args=[mapping_id]) + f"?organization_id={self.org.pk}"
        response = self.client.put(url, json.dumps({"column": other_col.id}), content_type="application/json")
        assert response.status_code == 400
        assert "column" in response.json()["errors"]
        assert SalesforceMapping.objects.get(pk=mapping_id).column_id == self.another_col.id

        # update to the organization's column works
        response = self.client.put(url, json.dumps({"column": self.benchmark_col.id}), content_type="application/json")
        assert response.status_code == 200
        assert SalesforceMapping.objects.get(pk=mapping_id).column_id == self.benchmark_col.id
