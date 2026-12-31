"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import UTC, datetime
from unittest import mock

import requests
from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from lxml import etree

# from seed.audit_template.audit_template import build_xml
from seed.audit_template.audit_template import AuditTemplate
from seed.data_importer.utils import kbtu_thermal_conversion_factors
from seed.landing.models import SEEDUser as User
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.models import ROLE_VIEWER
from seed.lib.tkbl.tkbl import EISA432_CODES
from seed.models import Meter, MeterReading, PropertyView, Uniformat
from seed.tasks import sync_audit_template
from seed.test_helpers.fake import (
    FakeCycleFactory,
    FakeElementFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
)
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.encrypt import _warn_once, encrypt_secret
from seed.utils.organizations import create_organization

# The organization's Audit Template API token, which must not appear in messages, progress data, or logs
AT_TOKEN = "secret-audit-template-token"


def token_echoing_response(status_code, reason, **echoed_request):
    """A failed Audit Template response whose body describes the request, including the token (and `echoed_request`)"""
    body = json.dumps({"error": reason, "request": {"token": AT_TOKEN, **echoed_request}})
    return mock.Mock(status_code=status_code, reason=reason, content=body.encode(), text=body)


class AuditTemplateViewTests(TestCase):
    def setUp(self):
        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)
        self.org.at_organization_token = encrypt_secret("fake at_api_token")
        self.org.audit_template_user = "fake at user"
        self.org.audit_template_password = encrypt_secret("password")
        self.org.audit_template_export_meters = True
        self.org.audit_template_export_measures = True
        self.org.save()

        self.client.login(**self.user_details)

        self.get_submission_url = reverse("api:v3:audit_template-get-submission", args=["1"])

        self.good_authenticate_response = mock.Mock()
        self.good_authenticate_response.status_code = 200
        self.good_authenticate_response.json = mock.Mock(return_value={"token": "fake token"})

        self.bad_authenticate_response = mock.Mock()
        self.bad_authenticate_response.status_code = 400
        self.bad_authenticate_response.content = {"error": "Invalid email, password or organization_token."}

        self.good_get_submission_response = mock.Mock()
        self.good_get_submission_response.status_code = 200
        self.good_get_submission_response.text = "submission response"
        self.good_get_submission_response.content = "submission response"

        self.secret_authenticate_response = mock.Mock()
        self.secret_authenticate_response.status_code = 200
        self.secret_authenticate_response.json = mock.Mock(return_value={"token": AT_TOKEN})

    @mock.patch("requests.request")
    def test_get_submission_from_audit_template(self, mock_request):
        # -- Act
        mock_request.side_effect = [self.good_authenticate_response, self.good_get_submission_response]
        response = self.client.get(self.get_submission_url, data={"organization_id": self.org.id})

        # -- Assert
        self.assertEqual(200, response.status_code, response.content)
        self.assertEqual(response.content, b"submission response")
        # the decrypted organization token and password are sent to authenticate
        form_data = mock_request.call_args_list[0].kwargs["files"]
        self.assertEqual(form_data["organization_token"], (None, "fake at_api_token"))
        self.assertEqual(form_data["password"], (None, "password"))

    @mock.patch("requests.request")
    def test_get_submission_with_undecryptable_credentials(self, mock_request):
        for field_name in ["at_organization_token", "audit_template_password"]:
            with self.subTest(field_name=field_name):
                original = getattr(self.org, field_name)
                with override_settings(SECRET_KEY="another-secret-key"):
                    setattr(self.org, field_name, encrypt_secret("undecryptable"))
                self.org.save()

                _warn_once.cache_clear()
                with self.assertLogs("seed.utils.encrypt", "WARNING") as logs:
                    response = self.client.get(self.get_submission_url, data={"organization_id": self.org.id})

                self.assertEqual(400, response.status_code, response.content)
                self.assertIn("can't be decrypted", response.json()["message"])
                self.assertIn(f"organization {self.org.id} {field_name}", logs.output[0])
                mock_request.assert_not_called()

                setattr(self.org, field_name, original)
                self.org.save()

    @mock.patch("requests.request")
    def test_get_submission_xml_from_audit_template(self, mock_request):
        # -- Act
        mock_request.side_effect = [self.good_authenticate_response, self.good_get_submission_response]
        response = self.client.get(self.get_submission_url, data={"organization_id": self.org.id, "report_format": "xml"})

        # -- Assert
        self.assertEqual(200, response.status_code, response.content)
        self.assertEqual(response["Content-Type"], "application/xml")
        # downloaded rather than displayed from SEED's origin
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="at_submission_1.xml"')
        self.assertEqual(response.content, b"submission response")

    @mock.patch("requests.request")
    def test_get_submission_requires_integer_id(self, mock_request):
        response = self.client.get(reverse("api:v3:audit_template-get-submission", args=["abc"]), data={"organization_id": self.org.id})

        self.assertEqual(response.status_code, 400)
        mock_request.assert_not_called()

    def _http_error(self, url):
        """An HTTPError like `raise_for_status`'s, whose text includes the URL"""
        response = requests.Response()
        response.status_code = 500
        response.reason = "Internal Server Error"
        response.url = url
        return requests.HTTPError(f"500 Server Error: Internal Server Error for url: {url}", response=response)

    @mock.patch("requests.request")
    def test_get_city_submissions_errors_do_not_include_the_token(self, mock_request):
        failed_response = mock.Mock()
        failed_response.raise_for_status.side_effect = self._http_error(
            f"{settings.AUDIT_TEMPLATE_HOST}/api/v2/rp/cities/36?token={AT_TOKEN}&per_page=100&status=Complies&page=1"
        )
        mock_request.side_effect = [self.secret_authenticate_response, failed_response]

        with self.assertLogs("seed.audit_template.audit_template", level="WARNING") as logs:
            submissions, message = AuditTemplate(self.org.id).get_city_submissions(36, "Complies")

        self.assertIsNone(submissions)
        self.assertEqual(message, "Expected 200 response from Audit Template get_city_submissions but got 500 Internal Server Error")
        self.assertNotIn(AT_TOKEN, "".join(logs.output))
        # the token is a parameter, not part of the URL
        _method, url = mock_request.call_args.args
        self.assertNotIn(AT_TOKEN, url)
        self.assertEqual(mock_request.call_args.kwargs["params"]["token"], AT_TOKEN)

    @mock.patch("requests.request")
    def test_get_submission_errors_do_not_include_the_token(self, mock_request):
        url = f"{settings.AUDIT_TEMPLATE_HOST}/api/v2/rp/submissions/1.pdf?token={AT_TOKEN}"
        for name, failure, expected_message in (
            # a failed response, whose body describes the request
            (
                "non-200 response",
                token_echoing_response(500, "Internal Server Error"),
                "Expected 200 response from Audit Template get_submission but got 500 Internal Server Error",
            ),
            # an exception, whose text includes the URL
            (
                "request exception",
                requests.ConnectionError(f"Max retries exceeded with url: {url}"),
                "Unexpected error from Audit Template",
            ),
        ):
            with self.subTest(name):
                mock_request.reset_mock()
                mock_request.side_effect = [self.secret_authenticate_response, failure]

                with self.assertLogs("seed.audit_template.audit_template", level="WARNING") as logs:
                    response = self.client.get(self.get_submission_url, data={"organization_id": self.org.id})

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"success": False, "message": expected_message})
                self.assertNotIn(AT_TOKEN, response.content.decode())
                self.assertIn(expected_message, "".join(logs.output))
                self.assertNotIn(AT_TOKEN, "".join(logs.output))
                _method, request_url = mock_request.call_args.args
                self.assertNotIn(AT_TOKEN, request_url)
                self.assertEqual(mock_request.call_args.kwargs["params"], {"token": AT_TOKEN})

    @mock.patch("seed.audit_template.audit_template._batch_export_to_audit_template.delay")
    @mock.patch("requests.request")
    def test_get_api_token_errors_do_not_include_the_credentials(self, mock_request, mock_delay):
        # a rejected authentication, whose body describes the request (e.g., the organization token)
        # (the decrypted organization token, as `setUp` stores it)
        organization_token = "fake at_api_token"
        mock_request.return_value = token_echoing_response(401, "Unauthorized", organization_token=organization_token)
        expected_message = "Expected 200 response from Audit Template get_api_token but got 401 Unauthorized"

        with self.assertLogs("seed.audit_template.audit_template", level="WARNING") as logs:
            response = self.client.post(
                reverse("api:v3:audit_template-batch-export-to-audit-template") + f"?organization_id={self.org.id}",
                {"property_view_ids": []},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"success": False, "message": expected_message})
        self.assertIn(expected_message, "".join(logs.output))
        for secret in (AT_TOKEN, organization_token):
            self.assertNotIn(secret, response.content.decode())
            self.assertNotIn(secret, "".join(logs.output))
        # only the authentication was requested, so no export started
        mock_request.assert_called_once()
        _method, request_url = mock_request.call_args.args
        self.assertTrue(request_url.endswith("/users/authenticate"))
        mock_delay.assert_not_called()

    @mock.patch("requests.request")
    def test_sync_progress_does_not_include_the_token(self, mock_request):
        self.org.audit_template_city_id = 36
        self.org.audit_template_status_types = "Complies"
        self.org.save()
        url = f"{settings.AUDIT_TEMPLATE_HOST}/api/v2/rp/cities/36?token={AT_TOKEN}&per_page=100&status=Complies&page=1"
        mock_request.side_effect = [self.secret_authenticate_response, requests.ConnectionError(f"Max retries exceeded with url: {url}")]

        # the task runs eagerly, so the progress data is finished
        progress, _ = AuditTemplate(self.org.id).batch_get_city_submission_xml([])

        self.assertEqual(progress["status"], "error")
        self.assertEqual(progress["message"], "Unexpected error from Audit Template")
        self.assertNotIn(AT_TOKEN, json.dumps(progress))
        self.assertNotIn(AT_TOKEN, json.dumps(ProgressData.from_key(progress["progress_key"]).result()))
        # the scheduled sync handles all of the organization's properties, so only its root users can read the progress
        self.assertEqual((progress["organization_id"], progress["access_level_instance_id"]), (self.org.id, self.org.root.id))

    @mock.patch("seed.audit_template.audit_template._batch_get_city_submission_xml.delay")
    def test_progress_keys_are_unique_per_run(self, mock_delay):
        at = AuditTemplate(self.org.id)

        progress_keys = [at.batch_get_city_submission_xml([])[0]["progress_key"] for _ in range(2)]

        # concurrent runs do not share progress data, whose key cannot be guessed from the organization
        self.assertNotEqual(progress_keys[0], progress_keys[1])
        for progress_key in progress_keys:
            self.assertFalse(progress_key.endswith(f":{self.org.id}"))
        self.assertEqual(mock_delay.call_count, 2)

    @mock.patch("seed.audit_template.audit_template._batch_get_city_submission_xml.delay")
    def test_sync_audit_template(self, mock_delay):
        self.org.audit_template_city_id = 36
        self.org.save()

        sync_audit_template(self.org.id)

        # the scheduled sync imports into all of the organization's properties
        mock_delay.assert_called_once()
        org_id, city_id, view_ids, default_cycle, _progress_key, access_level_instance_id = mock_delay.call_args.args
        assert (org_id, city_id, view_ids, default_cycle, access_level_instance_id) == (self.org.id, 36, [], None, None)

    def test_report_types(self):
        # -- Act
        url = reverse("api:v3:audit_template-report-types")
        response = self.client.get(url)

        # -- Assert
        self.assertEqual(200, response.status_code, response.content)
        result = response.json()
        self.assertEqual("success", result["status"])
        self.assertIsInstance(result["data"], list)
        self.assertIn("Demo City Report", result["data"])
        self.assertIn("Federal Energy and Water Audit Report", result["data"])


class AuditTemplateAccessLevelTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = self.cycle_factory.get_cycle()
        root_property = self.property_factory.get_property(access_level_instance=self.root_level_instance)
        self.root_view = self.property_view_factory.get_property_view(prprty=root_property, cycle=self.cycle)
        child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        self.child_view = self.property_view_factory.get_property_view(prprty=child_property, cycle=self.cycle)

    @mock.patch("seed.views.v3.audit_template.AuditTemplate.export_to_audit_template", return_value=("<xml/>", []))
    def test_export_buildingsync_at_file_is_restricted_to_access_level(self, mock_export):
        url = reverse("api:v3:audit_template-export-buildingsync-at-file")

        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id, "view_id": self.child_view.id})
        assert response.status_code == 200
        assert response.content == b"<xml/>"

        # a property outside of the user's access level instance subtree is not found
        response = self.client.get(url, {"organization_id": self.org.id, "view_id": self.root_view.id})
        assert response.status_code == 404
        assert response.json()["success"] is False

        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id, "view_id": self.root_view.id})
        assert response.status_code == 200
        assert mock_export.call_count == 2

    @mock.patch("seed.views.v3.audit_template.AuditTemplate.export_to_audit_template", return_value=("<xml/>", []))
    def test_export_buildingsync_at_file_rejects_missing_or_malformed_view_id(self, mock_export):
        url = reverse("api:v3:audit_template-export-buildingsync-at-file")
        self.login_as_root_member()

        for params in ({}, {"view_id": ""}, {"view_id": "abc"}):
            with self.subTest(params=params):
                response = self.client.get(url, {"organization_id": self.org.id, **params})
                assert response.status_code == 400
                assert response.json() == {"success": False, "message": "Query param `view_id` is either missing or invalid"}

        response = self.client.get(url, {"organization_id": self.org.id, "view_id": 999999999})
        assert response.status_code == 404
        assert response.json() == {"success": False, "message": "Cannot match a PropertyView with pk=999999999"}
        mock_export.assert_not_called()

    @mock.patch(
        "seed.views.v3.audit_template.AuditTemplate.batch_export_to_audit_template", return_value=({"progress_key": "fake key"}, [])
    )
    def test_batch_export_to_audit_template_is_restricted_to_access_level(self, mock_batch_export):
        url = reverse("api:v3:audit_template-batch-export-to-audit-template") + f"?organization_id={self.org.id}"
        body = {"property_view_ids": [self.root_view.id, self.child_view.id]}

        # properties outside of the user's access level instance subtree are not exported
        self.login_as_child_member()
        response = self.client.post(url, body, content_type="application/json")
        assert response.status_code == 200
        assert response.json() == {"progress_key": "fake key"}
        # and its progress is limited to the user's access level instance
        mock_batch_export.assert_called_once_with([self.child_view.id], access_level_instance_id=self.child_level_instance.id)

        mock_batch_export.reset_mock()
        self.login_as_root_member()
        response = self.client.post(url, body, content_type="application/json")
        assert response.status_code == 200
        mock_batch_export.assert_called_once()
        assert sorted(mock_batch_export.call_args.args[0]) == sorted([self.root_view.id, self.child_view.id])
        assert mock_batch_export.call_args.kwargs == {"access_level_instance_id": self.root_level_instance.id}

    def _set_audit_template_credentials(self):
        self.org.at_organization_token = encrypt_secret("fake at_api_token")
        self.org.audit_template_user = "fake at user"
        self.org.audit_template_password = encrypt_secret("password")
        self.org.save()

    @mock.patch("requests.request")
    def test_get_submission_is_restricted_to_root_users(self, mock_request):
        self._set_audit_template_credentials()
        authenticate_response = mock.Mock(status_code=200, json=mock.Mock(return_value={"token": "fake token"}))
        submission_response = mock.Mock(status_code=200, content=b"%PDF-1.4", text="<xml/>")
        mock_request.side_effect = lambda _method, url, **_kwargs: (
            authenticate_response if url.endswith("/users/authenticate") else submission_response
        )
        url = reverse("api:v3:audit_template-get-submission", args=["1"])
        root_viewer_user_details = {"username": "root_viewer@demo.com", "password": "test_pass"}
        self.org.add_member(User.objects.create_user(**root_viewer_user_details), self.org.root.id, ROLE_VIEWER)
        other_user_details = {"username": "other_owner@demo.com", "password": "test_pass"}
        create_organization(User.objects.create_user(**other_user_details), "other-organization")

        # the organization's token can fetch any of its submissions, including those of properties outside of the
        # user's access level instance subtree
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id})
        assert response.status_code == 403
        assert response.json()["success"] is False

        self.client.login(**other_user_details)
        response = self.client.get(url, {"organization_id": self.org.id})
        assert response.status_code == 403
        mock_request.assert_not_called()

        # any role of the root access level instance can, and the reports are downloaded
        self.client.login(**root_viewer_user_details)
        response = self.client.get(url, {"organization_id": self.org.id})
        assert response.status_code == 200
        assert response.content == b"%PDF-1.4"
        assert response["Content-Disposition"] == 'attachment; filename="at_submission_1.pdf"'

        response = self.client.get(url, {"organization_id": self.org.id, "report_format": "xml"})
        assert response.status_code == 200
        assert response.content == b"<xml/>"
        assert response["Content-Disposition"] == 'attachment; filename="at_submission_1.xml"'

    @mock.patch("seed.audit_template.audit_template._batch_export_to_audit_template.delay")
    @mock.patch("seed.audit_template.audit_template._get_city_submission_xml.delay")
    @mock.patch("seed.audit_template.audit_template._batch_get_city_submission_xml.delay")
    def test_progress_data_is_tagged(self, mock_batch_get, mock_get, mock_batch_export):
        self._set_audit_template_credentials()
        self.enterContext(mock.patch("seed.audit_template.audit_template.AuditTemplate.get_api_token", return_value=("fake token", "")))
        requests_by_name = {
            "batch_get_city_submission_xml": lambda: self.client.put(
                reverse("api:v3:audit_template-batch-get-city-submission-xml") + f"?organization_id={self.org.id}",
                {"view_ids": []},
                content_type="application/json",
            ),
            "get_city_submission_xml": lambda: self.client.put(
                reverse("api:v3:audit_template-get-city-submission-xml") + f"?organization_id={self.org.id}",
                {"city_id": 1, "custom_id_1": "child"},
                content_type="application/json",
            ),
            "batch_export_to_audit_template": lambda: self.client.post(
                reverse("api:v3:audit_template-batch-export-to-audit-template") + f"?organization_id={self.org.id}",
                {"property_view_ids": [self.child_view.id]},
                content_type="application/json",
            ),
        }

        for user_login, access_level_instance in (
            (self.login_as_child_member, self.child_level_instance),
            (self.login_as_root_member, self.root_level_instance),
        ):
            user_login()
            progress_keys = set()
            for func_name, make_request in requests_by_name.items():
                for _ in range(2):
                    response = make_request()
                    assert response.status_code == 200
                    progress = response.json()
                    assert progress["func_name"] == func_name
                    # only users of the user's access level instance or its ancestors can read it
                    assert (progress["organization_id"], progress["access_level_instance_id"]) == (self.org.id, access_level_instance.id)
                    progress_keys.add(progress["progress_key"])
            # each run has its own progress data
            assert len(progress_keys) == 6
        # the export task gets its own token, since task arguments are stored by the broker and included in error reports
        for call in mock_batch_export.call_args_list:
            assert "fake token" not in call.args

    def _mock_city_submissions(self):
        """Match a city submission to each of the root and child properties, returning the mocked property update"""
        self.org.audit_template_conditional_import = False
        self.org.save()
        for view, custom_id_1 in [(self.root_view, "root"), (self.child_view, "child")]:
            view.state.custom_id_1 = custom_id_1
            view.state.save()

        submissions = [
            {"id": i, "tax_id": tax_id, "created_at": "2015-06-01T00:00:00Z", "updated_at": "2015-06-01T00:00:00Z"}
            for i, tax_id in enumerate(["root", "child"])
        ]
        self.enterContext(
            mock.patch("seed.audit_template.audit_template.AuditTemplate.get_city_submissions", return_value=(submissions, ""))
        )
        self.enterContext(
            mock.patch("seed.audit_template.audit_template.AuditTemplate.get_submission", return_value=(mock.Mock(text="<xml/>"), ""))
        )
        return self.enterContext(
            mock.patch(
                "seed.views.v3.properties.PropertyViewSet.batch_update_with_building_sync",
                return_value={"success": 1, "failure": 0, "data": []},
            )
        )

    def test_batch_get_city_submission_xml_reports_update_errors(self):
        mock_update = self._mock_city_submissions()
        mock_update.side_effect = RuntimeError("Could not update 123 Main St")
        url = reverse("api:v3:audit_template-batch-get-city-submission-xml") + f"?organization_id={self.org.id}"

        self.login_as_root_member()
        with self.assertLogs("seed.audit_template.audit_template", "ERROR"):
            response = self.client.put(url, {"view_ids": []}, content_type="application/json")
        assert response.status_code == 200
        progress = self.client.get(reverse("api:v3:progress-detail", args=[response.json()["progress_key"]])).json()
        # the error is not replaced by a success, and doesn't describe the properties
        assert (progress["status"], progress["message"]) == ("error", "Unexpected Error")

    def test_batch_get_city_submission_xml_is_restricted_to_access_level(self):
        mock_update = self._mock_city_submissions()
        url = reverse("api:v3:audit_template-batch-get-city-submission-xml") + f"?organization_id={self.org.id}"

        # properties outside of the user's access level instance subtree are not updated
        self.login_as_child_member()
        response = self.client.put(url, {"view_ids": []}, content_type="application/json")
        assert response.status_code == 200
        mock_update.assert_called_once()
        assert [xml["property_view"] for xml in mock_update.call_args.args[0]] == [self.child_view.id]

        mock_update.reset_mock()
        self.login_as_root_member()
        response = self.client.put(url, {"view_ids": []}, content_type="application/json")
        assert response.status_code == 200
        mock_update.assert_called_once()
        assert sorted(xml["property_view"] for xml in mock_update.call_args.args[0]) == sorted([self.root_view.id, self.child_view.id])

    def test_get_city_submission_xml_is_restricted_to_access_level(self):
        mock_update = self._mock_city_submissions()
        url = reverse("api:v3:audit_template-get-city-submission-xml") + f"?organization_id={self.org.id}"

        # a property outside of the user's access level instance subtree is not updated
        self.login_as_child_member()
        response = self.client.put(url, {"city_id": 1, "custom_id_1": "root"}, content_type="application/json")
        assert response.status_code == 200
        mock_update.assert_not_called()

        response = self.client.put(url, {"city_id": 1, "custom_id_1": "child"}, content_type="application/json")
        assert response.status_code == 200
        mock_update.assert_called_once()
        assert [xml["property_view"] for xml in mock_update.call_args.args[0]] == [self.child_view.id]

        mock_update.reset_mock()
        self.login_as_root_member()
        response = self.client.put(url, {"city_id": 1, "custom_id_1": "root"}, content_type="application/json")
        assert response.status_code == 200
        mock_update.assert_called_once()
        assert [xml["property_view"] for xml in mock_update.call_args.args[0]] == [self.root_view.id]


class ExportToAuditTemplate(TestCase):
    def setUp(self):
        HOST = settings.AUDIT_TEMPLATE_HOST
        self.API_URL = f"{HOST}/api/v2"
        self.token_url = f"{self.API_URL}/users/authenticate"
        self.upload_url = f"{self.API_URL}/building_sync/upload"

        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)
        self.org.at_organization_token = encrypt_secret("fake")
        self.org.audit_template_user = "fake@.com"
        self.org.audit_template_password = encrypt_secret("password")
        self.org.audit_template_export_meters = True
        self.org.audit_template_export_measures = True
        self.org.property_display_field = "pm_property_id"
        self.org.save()
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)

        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=timezone.get_current_timezone()))
        self.default_cycle = self.cycle_factory.get_cycle(start=datetime(2020, 1, 1, tzinfo=timezone.get_current_timezone()))

        self.client.login(**self.user_details)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.view_factory = FakePropertyViewFactory(organization=self.org)
        self.state_factory = FakePropertyStateFactory(organization=self.org)
        self.element_factory = FakeElementFactory(organization=self.org)

        self.state1 = self.state_factory.get_property_state(
            property_name="property1",
            address_line_1="111 One St",
            gross_floor_area=1000,
            city="Denver",
            state="CO",
            postal_code="80209",
            year_built=2000,
        )
        self.state2 = self.state_factory.get_property_state(
            property_name="property ny",
            address_line_1="222 Two St",
            gross_floor_area=1000,
            city="New York",
            state="NY",
            postal_code="80209",
            year_built=2000,
        )
        # missing required fields
        self.state3 = self.state_factory.get_property_state(address_line_1=None)
        # existing audit_template_building_id (will be ignored)
        self.state4 = self.state_factory.get_property_state(
            audit_template_building_id="4444",
            property_name="property 4",
            address_line_1="444 Four St",
            gross_floor_area=1000,
            city="Denver",
            state="CO",
            postal_code="80209",
            year_built=2000,
        )

        self.view1 = self.view_factory.get_property_view(cycle=self.cycle, state=self.state1)
        self.view2 = self.view_factory.get_property_view(cycle=self.cycle, state=self.state2)
        self.view3 = self.view_factory.get_property_view(cycle=self.cycle, state=self.state3)
        self.view4 = self.view_factory.get_property_view(cycle=self.cycle, state=self.state4)

    def test_build_xml_from_property(self):
        """
        Properties must be exported to Audit Template as an XML
        """
        at = AuditTemplate(self.org.id)
        response1 = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)
        response2 = at.build_xml(self.state2, "Demo City Report", self.state2.pm_property_id)
        # property missing required fields
        response3 = at.build_xml(self.state3, "Demo City Report", self.state3.pm_property_id)

        self.assertEqual(tuple, type(response1))
        self.assertEqual(tuple, type(response2))
        self.assertEqual(tuple, type(response3))

        exp = "<auc:BuildingSync"
        self.assertEqual(str, type(response1[0]))
        self.assertEqual(exp, response1[0][:17])
        self.assertTrue("111 One St" in response1[0])
        self.assertFalse("222 Two St" in response1[0])

        self.assertEqual(str, type(response2[0]))
        self.assertEqual(exp, response2[0][:17])
        self.assertFalse("111 One St" in response2[0])
        self.assertTrue("222 Two St" in response2[0])

        self.assertEqual([], response1[1])
        self.assertEqual([], response2[1])

        # property missing required fields
        self.assertIsNone(response3[0])
        messages = response3[1]
        exp_error = f"Validation Error. {self.state3.pm_property_id} must have property_name"
        self.assertEqual("error", messages[0])
        self.assertEqual(exp_error, messages[1])

    def test_display_name_matches_the_app(self):
        """Messages name a property by its display field, a column or an extra data field, or else by its ID"""
        at = AuditTemplate(self.org.id)
        self.state3.pm_property_id = "PM-3"
        self.state3.extra_data = {"Nickname": "Three"}
        self.state3.save()
        assert at.display_name(self.state3) == "PM-3"

        self.org.property_display_field = "Nickname"
        self.org.save()
        at = AuditTemplate(self.org.id)
        assert at.display_name(self.state3) == "Three"

        self.state3.extra_data = {}
        self.state3.save()
        assert at.display_name(self.state3) == f"Property {self.view3.property_id}"

    def test_export_buildingsync_at_file_returns_the_validation_message(self):
        url = reverse("api:v3:audit_template-export-buildingsync-at-file")
        response = self.client.get(url, {"organization_id": self.org.id, "view_id": self.view3.id})
        assert response.status_code == 400
        assert response.json() == {
            "success": False,
            "message": f"Validation Error. Property {self.view3.property_id} must have property_name",
        }

        response = self.client.get(url, {"organization_id": self.org.id, "view_id": self.view1.id})
        assert response.status_code == 200
        assert response.content.startswith(b"<auc:BuildingSync")

    def test_build_xml_converts_state_name_to_code(self):
        """BuildingSync's auc:State only allows 2-letter codes"""
        self.state1.state = "Colorado"
        self.state1.save()

        at = AuditTemplate(self.org.id)
        xml, messages = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)

        self.assertEqual([], messages)
        tree = etree.XML(xml.encode())
        states = tree.xpath("//auc:Address/auc:State", namespaces={"auc": "http://buildingsync.net/schemas/bedes-auc/2019"})
        self.assertEqual(["CO"], [s.text for s in states])

    def test_build_xml_keeps_state_code(self):
        """Orgs that already store 2-letter codes still export a valid auc:State"""
        at = AuditTemplate(self.org.id)
        for value in ["CO", "co"]:
            with self.subTest(state=value):
                self.state1.state = value
                self.state1.save()

                xml, messages = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)

                self.assertEqual([], messages)
                tree = etree.XML(xml.encode())
                states = tree.xpath("//auc:Address/auc:State", namespaces={"auc": "http://buildingsync.net/schemas/bedes-auc/2019"})
                self.assertEqual(["CO"], [s.text for s in states])

    def test_build_xml_from_property_with_meter_readings(self):
        # Set Up
        self.meter = Meter.objects.create(property_id=self.view1.property_id, type=Meter.ELECTRICITY_GRID)
        MeterReading.objects.create(
            start_time=datetime(2019, 1, 1, 0, 0, 0, tzinfo=UTC),
            end_time=datetime(2019, 2, 1, 0, 0, 0, tzinfo=UTC),
            reading=123,
            meter_id=self.meter.id,
            conversion_factor=1,
        )

        # Action
        at = AuditTemplate(self.org.id)
        response = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)

        # Assert
        # # is tree
        self.assertEqual(tuple, type(response))
        tree = etree.XML(response[0])

        # # has 2 scenario
        scenarios = tree.findall("auc:Facilities/auc:Facility/auc:Reports/auc:Report/auc:Scenarios/auc:Scenario", namespaces=tree.nsmap)
        self.assertEqual(2, len(scenarios))

        # # First scenario is available energy report
        scenario1 = scenarios[0]
        self.assertEqual("Audit Template Available Energy", scenario1.find("auc:ScenarioName", namespaces=tree.nsmap).text)
        meter_types = scenario1.findall("auc:ResourceUses/auc:ResourceUse", namespaces=tree.nsmap)
        self.assertEqual(1, len(meter_types))
        meter_type = meter_types[0]
        # # Resource Uses has Electricity and kWh
        resource = meter_type.find("auc:EnergyResource", namespaces=tree.nsmap)
        meter_unit = meter_type.find("auc:ResourceUnits", namespaces=tree.nsmap)
        self.assertEqual(resource.text, "Electricity")
        self.assertEqual(meter_unit.text, "kWh")

        # # 2nd scenario has meter and readings
        scenario = scenarios[1]
        # # scenario has 1 meter
        meters = scenario.findall("auc:ResourceUses/auc:ResourceUse", namespaces=tree.nsmap)
        self.assertEqual(1, len(meters))

        # # scenario has 1 meter reading
        meter_readings = scenario.findall("auc:TimeSeriesData/auc:TimeSeries", namespaces=tree.nsmap)
        self.assertEqual(1, len(meter_readings))
        meter_reading = meter_readings[0]

        start_time = meter_reading.find("auc:StartTimestamp", namespaces=tree.nsmap)
        end_time = meter_reading.find("auc:EndTimestamp", namespaces=tree.nsmap)
        # get the timeseries ID attribute from teh timeseries element
        timeseries_id = meter_reading.attrib["ID"]

        self.assertEqual(start_time.text, datetime(2019, 1, 1, 0, 0, 0, tzinfo=UTC).isoformat())
        self.assertEqual(end_time.text, datetime(2019, 2, 1, 0, 0, 0, tzinfo=UTC).isoformat())

        # # scenario has 1 all resource total
        totals = scenario.findall("auc:AllResourceTotals/auc:AllResourceTotal", namespaces=tree.nsmap)
        self.assertEqual(1, len(totals))
        total = totals[0]
        reading = total.find("auc:SiteEnergyUse", namespaces=tree.nsmap)
        # assert reading has been property converted to kWh from its stored value in kBtu
        factors = kbtu_thermal_conversion_factors("US")
        kBtu_to_kWh = factors["Electric"]["kWh (thousand Watt-hours)"]
        self.assertEqual(float(reading.text), (123 / kBtu_to_kWh))
        # assert that all resource total user defined field FieldName equal to 'Linked Time Series ID' has
        # a matching FieldValue of timeseries_id
        self.assertEqual(
            timeseries_id,
            total.find(
                "auc:UserDefinedFields/auc:UserDefinedField[auc:FieldName='Linked Time Series ID']/auc:FieldValue", namespaces=tree.nsmap
            ).text,
        )

    def test_build_xml_from_property_with_measures(self):
        # Set Up
        # NOTE: when the tkbl is rebuilt, the SCOPE_ONE_EMISSION_CODES ordering might change
        # currently, first element is: A101090 - Building Envelope Modifications - Insulate foundation
        self.element1 = self.element_factory.get_element(
            property=self.view1.property, code=Uniformat.objects.filter(code__in=EISA432_CODES)[1]
        )
        # second element is: Increase floor insulation - Building Envelope Modifications - Increase floor insulation
        # (both have same technology category)
        self.element2 = self.element_factory.get_element(
            property=self.view1.property, code=Uniformat.objects.filter(code__in=EISA432_CODES)[2]
        )

        # Action
        at = AuditTemplate(self.org.id)
        response = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)

        # Assert
        # # is tree
        self.assertEqual(tuple, type(response))
        tree = etree.XML(response[0])
        measures = tree.find("auc:Facilities/auc:Facility/auc:Measures", namespaces=tree.nsmap)
        building_envelope_mods = measures.findall(
            "auc:Measure/auc:TechnologyCategories/auc:TechnologyCategory/auc:BuildingEnvelopeModifications", namespaces=tree.nsmap
        )

        self.assertSetEqual(
            {
                "Air seal envelope",
                "Add attic/knee wall insulation",
                "Insulate thermal bypasses",
                "Increase wall insulation",
                "Increase floor insulation",
            },
            {m.find("auc:MeasureName", namespaces=tree.nsmap).text for m in building_envelope_mods},
        )

    def test_build_xml_from_property_with_measures_and_meters_org_settings(self):
        # Set Up
        self.org.audit_template_export_meters = False
        self.org.audit_template_export_measures = False
        self.org.save()

        self.element1 = self.element_factory.get_element(
            property=self.view1.property, code=Uniformat.objects.filter(code__in=EISA432_CODES)[1]
        )
        self.element2 = self.element_factory.get_element(
            property=self.view1.property, code=Uniformat.objects.filter(code__in=EISA432_CODES)[2]
        )

        self.meter = Meter.objects.create(property_id=self.view1.property_id, type=Meter.ELECTRICITY_GRID)
        MeterReading.objects.create(
            start_time=datetime(2019, 1, 1, 0, 0, 0, tzinfo=UTC),
            end_time=datetime(2019, 2, 1, 0, 0, 0, tzinfo=UTC),
            reading=123,
            meter_id=self.meter.id,
            conversion_factor=1,
        )

        # Action
        at = AuditTemplate(self.org.id)
        response = at.build_xml(self.state1, "Demo City Report", self.state1.pm_property_id)

        # Assert
        # # is tree
        self.assertEqual(tuple, type(response))
        tree = etree.XML(response[0])

        # # has 0 scenarios
        scenarios = tree.findall("auc:Facilities/auc:Facility/auc:Reports/auc:Report/auc:Scenarios/auc:Scenario", namespaces=tree.nsmap)
        self.assertEqual(0, len(scenarios))

        # # tree has 0 measures
        measures = tree.findall("auc:Facilities/auc:Facility/auc:Measures", namespaces=tree.nsmap)
        self.assertEqual(0, len(measures))

    @mock.patch("requests.request")
    def test_export_to_audit_template(self, mock_request):
        """
        Converts properties to xmls and exports to Audit Template
        """

        at = AuditTemplate(self.org.id)
        token = "fake token"

        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = json.return_value = {
            "rp_buildings": {"Building-1": "https://fake.gov/rp/buildings/1111"},
            "rp_nyc_properties": {},
        }
        mock_request.return_value = mock_response

        # existing property
        response, messages = at.export_to_audit_template(self.state4, token)
        self.assertIsNone(response)
        exp = ["info", f"Property {self.view4.property_id}: Existing Audit Template Property"]
        self.assertEqual(exp, messages)

        # invalid property
        response, messages = at.export_to_audit_template(self.state3, token)
        self.assertIsNone(response)
        exp = ["error", f"Validation Error. Property {self.view3.property_id} must have property_name"]
        self.assertEqual(exp, messages)

        # valid property
        response, messages = at.export_to_audit_template(self.state1, token)
        self.assertEqual([], messages)
        exp = {"rp_buildings": {"Building-1": "https://fake.gov/rp/buildings/1111"}, "rp_nyc_properties": {}}
        self.assertEqual(exp, response.json())

    @mock.patch("requests.request")
    def test_batch_export_to_audit_template(self, mock_request):
        """
        Exports multiple properties to Audit Template
        """
        at = AuditTemplate(self.org.id)

        mock_authenticate_response = mock.Mock()
        mock_authenticate_response.status_code = 200
        mock_authenticate_response.json.return_value = {"token": "fake token"}

        mock_export1_response = mock.Mock()
        mock_export1_response.status_code = 200
        mock_export1_response.json.return_value = {
            "rp_buildings": {"Building-1": "https://fake.gov/rp/buildings/1111"},
            "rp_nyc_properties": {},
        }

        mock_export2_response = mock.Mock()
        mock_export2_response.status_code = 200
        mock_export2_response.json.return_value = {
            "rp_buildings": {"Building-1": "https://fake.gov/rp/buildings/2222"},
            "rp_nyc_properties": {},
        }
        # the export authenticates before starting the task, which authenticates itself
        mock_request.side_effect = [mock_authenticate_response, mock_authenticate_response, mock_export1_response, mock_export2_response]

        # check status of audit_template_building_ids
        self.assertIsNone(self.state1.audit_template_building_id)
        self.assertIsNone(self.state2.audit_template_building_id)
        self.assertIsNone(self.state3.audit_template_building_id)
        self.assertEqual("4444", self.state4.audit_template_building_id)

        # PostgreSQL returns rows in any order unless the query sets one, so make the wrong order certain
        self.enterContext(mock.patch.object(PropertyView._meta, "ordering", ["-id"]))

        results, _ = at.batch_export_to_audit_template([self.view1.id, self.view2.id, self.view3.id, self.view4.id])
        message = results["message"]
        self.assertEqual(["error", "info", "success"], sorted(message.keys()))
        # refresh data
        self.state1.refresh_from_db()
        self.state2.refresh_from_db()
        self.state3.refresh_from_db()
        self.state4.refresh_from_db()

        success = message["success"]
        info = message["info"]
        error = message["error"]

        self.assertEqual(2, success["count"])
        self.assertEqual(1, info["count"])
        self.assertEqual(1, error["count"])

        details = success["details"]
        self.assertEqual(self.view1.id, details[0]["view_id"])
        self.assertEqual("1111", details[0]["at_building_id"])
        self.assertEqual("1111", self.state1.audit_template_building_id)

        self.assertEqual(self.view2.id, details[1]["view_id"])
        self.assertEqual("2222", success["details"][1]["at_building_id"])
        self.assertEqual("2222", self.state2.audit_template_building_id)

        details = error["details"]
        exp = f"Validation Error. Property {self.view3.property_id} must have property_name"
        self.assertEqual(self.view3.id, details[0]["view_id"])
        self.assertEqual(exp, details[0]["message"])
        self.assertIsNone(self.state3.audit_template_building_id)

        details = info["details"]
        exp = f"Property {self.view4.property_id}: Existing Audit Template Property"
        self.assertEqual(self.view4.id, details[0]["view_id"])
        self.assertEqual(exp, details[0]["message"])
        self.assertEqual("4444", self.state4.audit_template_building_id)

    @mock.patch("requests.request")
    def test_batch_export_to_audit_template_reports_failed_authentication(self, mock_request):
        # the export authenticates before starting the task, which authenticates again
        authenticate_response = mock.Mock(status_code=200, json=mock.Mock(return_value={"token": AT_TOKEN}))
        for failed_response, message in (
            # e.g., a proxy's error page
            (
                mock.Mock(status_code=200, json=mock.Mock(side_effect=ValueError("not JSON")), text=f"<html>{AT_TOKEN}</html>"),
                "Expected a JSON response from Audit Template get_api_token",
            ),
            (
                mock.Mock(status_code=200, json=mock.Mock(return_value={"error": "no token"})),
                "Expected a token from Audit Template get_api_token",
            ),
        ):
            with self.subTest(message=message):
                mock_request.reset_mock()
                mock_request.side_effect = [authenticate_response, failed_response]
                with self.assertLogs("seed.audit_template.audit_template", level="WARNING"):
                    results, _ = AuditTemplate(self.org.id).batch_export_to_audit_template([self.view1.id])

                # the task finishes its progress with the error, rather than leaving clients polling it forever
                progress = ProgressData.from_key(results["progress_key"]).result()
                self.assertEqual((progress["status"], progress["message"]), ("error", message))
                self.assertNotIn(AT_TOKEN, json.dumps(progress))
                # and nothing was uploaded
                self.assertEqual(mock_request.call_count, 2)

    @mock.patch("requests.request")
    def test_batch_export_to_audit_template_errors_do_not_include_the_token(self, mock_request):
        authenticate_response = mock.Mock(status_code=200, json=mock.Mock(return_value={"token": AT_TOKEN}))
        # a rejected upload, whose body describes the request
        mock_request.side_effect = [authenticate_response, authenticate_response, token_echoing_response(422, "Unprocessable Entity")]

        # the task runs eagerly, so the progress data is finished
        with self.assertLogs("seed.audit_template.audit_template", level="WARNING") as logs:
            results, _ = AuditTemplate(self.org.id).batch_export_to_audit_template([self.view1.id])

        expected_message = "Expected 200 response from Audit Template upload but got 422 Unprocessable Entity"
        expected_details = [{"view_id": self.view1.id, "message": f"Property {self.view1.property_id}: {expected_message}"}]
        self.assertEqual(results["message"], {"error": {"count": 1, "details": expected_details}})
        self.assertNotIn(AT_TOKEN, json.dumps(results))
        self.assertNotIn(AT_TOKEN, json.dumps(ProgressData.from_key(results["progress_key"]).result()))
        self.assertIn(expected_message, "".join(logs.output))
        self.assertNotIn(AT_TOKEN, "".join(logs.output))
        # the token was sent in the upload's body
        _method, upload_url = mock_request.call_args.args
        self.assertEqual(upload_url, self.upload_url)
        self.assertEqual(mock_request.call_args.kwargs["data"], {"token": AT_TOKEN})
        self.state1.refresh_from_db()
        self.assertIsNone(self.state1.audit_template_building_id)


# For developer use only. Must be run with live submission data.
@override_settings(AUDIT_TEMPLATE_HOST="https://staging.labworks.org")
class AuditTemplateSubmissionImport(TestCase):
    def setUp(self):
        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)
        # To run test, enter valid audit template credentials (the token and password encrypted, e.g., encrypt_secret("password"))
        self.org.at_organization_token = False
        self.org.audit_template_user = False
        self.org.audit_template_password = False
        self.skip_test = (
            not self.org.at_organization_token
            or not self.org.audit_template_user
            or not self.org.audit_template_password
            or settings.AUDIT_TEMPLATE_HOST != "https://staging.labworks.org"
        )

        self.org.audit_template_conditional_import = False
        self.org.audit_template_status_types = "Complies"
        self.org.audit_template_city_id = 36
        self.org.save()
        self.at = AuditTemplate(self.org.id)

        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)

        self.cycle2023 = self.cycle_factory.get_cycle(
            start=datetime(2023, 1, 1, tzinfo=timezone.get_current_timezone()),
            end=datetime(2024, 1, 1, tzinfo=timezone.get_current_timezone()),
        )
        self.cycle2020 = self.cycle_factory.get_cycle(
            start=datetime(2020, 1, 1, tzinfo=timezone.get_current_timezone()),
            end=datetime(2021, 1, 1, tzinfo=timezone.get_current_timezone()),
        )

        self.client.login(**self.user_details)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.view_factory = FakePropertyViewFactory(organization=self.org)
        self.state_factory = FakePropertyStateFactory(organization=self.org)

        self.state1 = self.state_factory.get_property_state(address_line_1="old address 1", custom_id_1="ABC123")
        self.state2 = self.state_factory.get_property_state(address_line_1="old address 2", custom_id_1="ABC123")
        self.state3 = self.state_factory.get_property_state(address_line_1="old address 3", custom_id_1="not_a_match")
        self.state4 = self.state_factory.get_property_state(address_line_1="old address 4")

        self.view1 = self.view_factory.get_property_view(cycle=self.cycle2023, state=self.state1)
        self.view2 = self.view_factory.get_property_view(cycle=self.cycle2020, state=self.state2)
        self.view3 = self.view_factory.get_property_view(cycle=self.cycle2023, state=self.state3)
        self.view4 = self.view_factory.get_property_view(cycle=self.cycle2020, state=self.state4)

    def test_audit_template_submissions(self):
        if self.skip_test:
            self.skipTest("This test is skipped in non-development environments as it is only relevant for developer checks.")

        assert self.view1.state.address_line_1 == "old address 1"
        assert self.view2.state.address_line_1 == "old address 2"
        assert self.view3.state.address_line_1 == "old address 3"
        assert self.view4.state.address_line_1 == "old address 4"

        assert not self.view1.state.audit_template_building_id
        assert not self.view1.state.extra_data

        self.at.batch_get_city_submission_xml([])

        for view in [self.view1, self.view2, self.view3, self.view4]:
            view.refresh_from_db()

        # view1's state is the only state that matches the AT response's tax_id (custom_id_1) and cycle dates
        assert self.view1.state.address_line_1 == "ABC Street", (
            "IMPORTANT: To run this test ensure that org setting audit_template_status_types includes the submission status on AT."
        )
        assert self.view2.state.address_line_1 == "old address 2"
        assert self.view3.state.address_line_1 == "old address 3"
        assert self.view4.state.address_line_1 == "old address 4"

        assert self.view1.state.extra_data
        assert self.view1.state.audit_template_building_id == "1182"

    def test_audit_template_submissions_view(self):
        if self.skip_test:
            self.skipTest("This test is skipped in non-development environments as it is only relevant for developer checks.")

        self.view1.state.address_line_1 = "old address 1"
        self.view1.state.save()

        assert self.view1.state.address_line_1 == "old address 1"
        assert self.view2.state.address_line_1 == "old address 2"
        assert self.view3.state.address_line_1 == "old address 3"
        assert self.view4.state.address_line_1 == "old address 4"

        url = reverse("api:v3:audit_template-batch-get-city-submission-xml") + f"?organization_id={self.org.id}"
        params = {"city_id": self.org.audit_template_city_id}
        self.client.put(url, params, content_type="application/json")

        for view in [self.view1, self.view2, self.view3, self.view4]:
            view.refresh_from_db()
        assert self.view1.state.address_line_1 == "ABC Street", (
            "IMPORTANT: To run this test ensure that org setting audit_template_status_types includes the submission status on AT."
        )
        assert self.view2.state.address_line_1 == "old address 2"
        assert self.view3.state.address_line_1 == "old address 3"
        assert self.view4.state.address_line_1 == "old address 4"

    def test_audit_template_single_submission(self):
        if self.skip_test:
            self.skipTest("This test is skipped in non-development environments as it is only relevant for developer checks.")

        self.view1.state.address_line_1 = "old address 1"
        self.view1.state.save()

        url = reverse("api:v3:audit_template-get-city-submission-xml") + f"?organization_id={self.org.id}"
        params = {"city_id": self.org.audit_template_city_id, "custom_id_1": self.view1.state.custom_id_1}
        self.client.put(url, params, content_type="application/json")

        self.view1.refresh_from_db()
        assert self.view1.state.address_line_1 == "ABC Street"
