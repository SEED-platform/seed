"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:author Paul Munday <paul@paulmunday.net>
"""

import json
import locale
import os
import tempfile
import zipfile
from datetime import datetime
from io import BytesIO
from os import path
from pathlib import Path
from unittest import mock, skipUnless

import openpyxl
import pandas as pd
import pytest
import requests
import xmltodict
from django.test import TestCase
from django.urls import reverse_lazy
from openpyxl import load_workbook

from seed.data_importer.models import ImportRecord
from seed.landing.models import SEEDUser as User
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization
from seed.views.v3.portfolio_manager import PMError, PortfolioManagerImport

PM_UN = "SEED_PM_UN"
PM_PW = "SEED_PM_PW"
# Only run these tests if credentials are set
HAS_PM_CREDENTIALS = bool(os.environ.get(PM_UN) and os.environ.get(PM_PW))
pm_skip_test_check = skipUnless(HAS_PM_CREDENTIALS, f"Set {PM_UN} and {PM_PW} to run the tests that contact ESPM")


class PortfolioManagerImportTest(TestCase):
    @pm_skip_test_check
    def test_unsuccessful_login(self):
        # To test a successful login, we'd have to include valid PM credentials, which we don't want to do,
        # so I will at least test an unsuccessful login attempt here
        pmi = PortfolioManagerImport("bad_username", "bad_password")
        with pytest.raises(PMError):
            pmi.login_and_set_cookie_header()

    def test_get_template_by_name(self):
        template_1 = {"id": 1, "name": "first"}
        template_2 = {"id": 2, "name": "second"}
        template_set = [template_1, template_2]
        self.assertDictEqual(template_1, PortfolioManagerImport.get_template_by_name(template_set, "first"))
        self.assertDictEqual(template_2, PortfolioManagerImport.get_template_by_name(template_set, "second"))
        with pytest.raises(PMError, match="Could not find a matching template"):
            PortfolioManagerImport.get_template_by_name(template_set, "missing")

    @staticmethod
    def _notification(notification_id, code, url="/old"):
        return {
            "id": notification_id,
            "notificationTypeCode": {"code": code},
            "notificationParameters": [{"url": ""}, {"url": url}],
        }

    def _run_meter_download(self, notification_pages, downloads=None, property_ids=(1,)):
        """Run generate_and_download_meter_data against mocked PM responses.

        notification_pages: what each notifications.json call returns, in order (the first is the pre-submit baseline).
        downloads: the responses to each attempt's download, by default one that can't be checked
        Returns (result or raised PMError, mocked requests.get).
        """
        csrf_page = mock.Mock(text='<meta name="_csrf_header" content="X-CSRF"/><meta name="_csrf" content="token"/>')
        downloads = downloads or [mock.Mock(status_code=200, content=b"excel")]
        notification_responses = iter(
            mock.Mock(status_code=200, json=mock.Mock(return_value={"result": {"items": page}})) for page in notification_pages
        )

        def fake_post(url, **kwargs):
            if url.endswith("notifications.json"):
                # newest first is what lets accounts with more than one page of notices see the new download
                assert '"ascending":false' in kwargs["data"]
                return next(notification_responses)
            return mock.Mock(status_code=200)  # createCustomDownloadSubmit

        pm = PortfolioManagerImport("un", "pw")
        pm.authenticated_headers = {"Cookie": "SESSION=x"}
        with (
            mock.patch("seed.views.v3.portfolio_manager.requests.get", side_effect=[r for d in downloads for r in (csrf_page, d)]) as get,
            mock.patch("seed.views.v3.portfolio_manager.requests.post", side_effect=fake_post),
            mock.patch("seed.views.v3.portfolio_manager.time.sleep"),
        ):
            try:
                return pm.generate_and_download_meter_data(list(property_ids), datetime(2023, 1, 1), datetime(2023, 12, 31)), get
            except PMError as e:
                return e, get

    @staticmethod
    def _download(total, property_ids, meter_ids=10, readings=()):
        """returns a custom download, whose Meters sheet counts its properties and lists those with meters, and whose
        Meter Entries sheet has each property's readings, as (start, end) or (start, end, delivery) dates"""
        workbook = openpyxl.Workbook()
        meters = workbook.active
        meters.title = "Meters"
        entries = workbook.create_sheet("Meter Entries")
        for sheet, header in (
            (meters, ["Property Name", "Portfolio Manager ID", "Portfolio Manager Meter ID"]),
            (entries, ["Property Name", "Portfolio Manager ID", "Portfolio Manager Meter ID", "Start Date", "End Date", "Delivery Date"]),
        ):
            for row in (["My Portfolio: Test"], ["12/09/2026 11:57 AM EST"], [f"Total Properties: {total}"], [None], [None], header):
                sheet.append(row)
        for property_id in property_ids:
            meters.append(["Building", float(property_id), float(property_id * meter_ids)])
            for reading in readings:
                entries.append(["Building", float(property_id), float(property_id * meter_ids), *reading])
        content = BytesIO()
        workbook.save(content)
        return mock.Mock(status_code=200, content=content.getvalue())

    def _pages(self, attempts):
        """returns notifications.json pages for attempts that each find their new notice on the first poll"""
        pages, seen = [], self._notification(1, "CUSTOMPORTFOLIODOWNLOAD")
        for attempt in range(attempts):
            new = self._notification(100 + attempt, "CUSTOMPORTFOLIODOWNLOAD", url=f"/{attempt}")
            pages += [[seen], [new]]
            seen = new
        return pages

    def test_meter_download_retries_another_requests_download(self):
        # an account has one custom download, which another request regenerated: first with a property this one didn't
        # request, then with fewer properties
        own = self._download(2, [1, 2])
        for other in (self._download(2, [2, 3]), self._download(1, [1])):
            with self.subTest(other=other):
                result, get = self._run_meter_download(self._pages(2), downloads=[other, own], property_ids=(1, 2))
                assert result == own.content
                assert get.call_count == 4  # a csrf page and a download for each attempt

    def test_meter_download_accepts_ids_portfolio_manager_leaves_out(self):
        # Portfolio Manager leaves out ids that aren't in the account, so the same download twice is this one's
        downloads = [self._download(1, [1]), self._download(1, [1])]
        result, _ = self._run_meter_download(self._pages(2), downloads=downloads, property_ids=(1, 99))
        assert result == downloads[1].content

    def test_meter_download_retries_a_failed_download(self):
        own = self._download(1, [1])
        for failure in (
            mock.Mock(status_code=500),
            # e.g., while another request regenerated the file
            requests.exceptions.ChunkedEncodingError("Response ended prematurely"),
            requests.exceptions.ConnectionError(),
            requests.exceptions.Timeout(),
        ):
            with self.subTest(failure=failure):
                result, _ = self._run_meter_download(self._pages(2), downloads=[failure, own])
                assert result == own.content

    def test_meter_download_confirms_a_download_without_every_requested_property(self):
        # properties without meters aren't listed, so this could be another request's, e.g., for properties 1 and 3,
        # where 3 has no meters
        other, own = self._download(2, [1]), self._download(2, [1, 2])
        result, _ = self._run_meter_download(self._pages(2), downloads=[other, own], property_ids=(1, 2))
        assert result == own.content

        # or this request's, where 2 has no meters, if another attempt gives the same rows
        downloads = [self._download(2, [1]), self._download(2, [1])]
        result, _ = self._run_meter_download(self._pages(2), downloads=downloads, property_ids=(1, 2))
        assert result == downloads[1].content

        # but not if the rows differ, as for another request with other dates
        downloads = [self._download(1, [1], meter_ids=11), self._download(1, [1]), self._download(1, [1])]
        result, get = self._run_meter_download(self._pages(3), downloads=downloads, property_ids=(1, 2))
        assert result == downloads[2].content
        assert get.call_count == 6

    def test_meter_download_retries_a_download_for_other_dates(self):
        # the requested dates are 2023, and a download doesn't say which dates it was requested for, but its readings do
        other = self._download(1, [1], readings=[(datetime(2022, 1, 1), datetime(2022, 2, 1))])
        own = self._download(
            1, [1], readings=[(datetime(2022, 12, 15), datetime(2023, 1, 15)), (datetime(2023, 1, 15), datetime(2023, 2, 15))]
        )
        result, get = self._run_meter_download(self._pages(2), downloads=[other, own])
        assert result == own.content
        assert get.call_count == 4

        # even if it comes twice
        result, _ = self._run_meter_download(self._pages(3), downloads=[other, other, own])
        assert result == own.content

        # or has a delivered meter's readings, which only have a delivery date
        other = self._download(1, [1], readings=[("Not Available", "Not Available", datetime(2022, 3, 5))])
        own = self._download(1, [1], readings=[("Not Available", "Not Available", datetime(2023, 3, 5))])
        result, get = self._run_meter_download(self._pages(2), downloads=[other, own])
        assert result == own.content
        assert get.call_count == 4

    def test_meter_download_returns_a_malformed_download_unchecked(self):
        # a read-only workbook's sheets are only parsed when they're read
        valid = BytesIO(self._download(1, [1]).content)
        malformed = BytesIO()
        with zipfile.ZipFile(valid) as source, zipfile.ZipFile(malformed, "w") as target:
            for item in source.infolist():
                data = source.read(item)
                # cut off part way through its rows
                target.writestr(item, data[: len(data) // 2] if item.filename == "xl/worksheets/sheet1.xml" else data)
        download = mock.Mock(status_code=200, content=malformed.getvalue())
        result, _ = self._run_meter_download(self._pages(1), downloads=[download])
        assert result == download.content

    def test_meter_download_retries_a_larger_download(self):
        # a download with more properties than requested is another request's, even if it comes twice
        other, own = self._download(2, [1]), self._download(1, [1])
        result, _ = self._run_meter_download(self._pages(3), downloads=[other, other, own])
        assert result == own.content

    def test_meter_download_gives_up_on_other_requests_downloads(self):
        downloads = [self._download(2, [1, 2]) for _ in range(3)]
        result, get = self._run_meter_download(self._pages(3), downloads=downloads)
        assert isinstance(result, PMError)
        assert "another request's custom download" in str(result)
        assert get.call_count == 6

    def test_meter_download_finds_new_notice_with_over_100_notifications(self):
        # an account with a long history, whose newest notice is a download from an earlier request
        history = [self._notification(i, "TRANSFERPROPERTYNOTIFICATION") for i in range(1, 101)]
        history.insert(0, self._notification(500, "CUSTOMPORTFOLIODOWNLOAD", url="/stale"))
        new_download = self._notification(600, "CUSTOMPORTFOLIODOWNLOAD", url="/new")

        result, get = self._run_meter_download([history, history, [new_download, *history]])

        assert result == b"excel"
        assert get.call_args_list[-1].args[0] == "https://portfoliomanager.energystar.gov/pm/new"

    def test_meter_download_finds_new_notice_with_a_lower_id(self):
        # ESPM replaces the previous download's notice, and the new one's id can be lower, so `53609131` can be followed
        # by `53609103`
        stale = self._notification(53609131, "CUSTOMPORTFOLIODOWNLOAD", url="/stale")
        new_download = self._notification(53609103, "CUSTOMPORTFOLIODOWNLOAD", url="/new")

        result, get = self._run_meter_download([[stale], [stale], [new_download]])

        assert result == b"excel"
        assert get.call_args_list[-1].args[0] == "https://portfoliomanager.energystar.gov/pm/new"

    def test_meter_download_raises_without_fetching_when_no_new_notice(self):
        history = [self._notification(500, "CUSTOMPORTFOLIODOWNLOAD", url="/stale")]

        result, get = self._run_meter_download([history] * 25)

        assert isinstance(result, PMError)
        assert "custom report not generated" in str(result)
        assert get.call_count == 1  # only the csrf page; the stale download link is never fetched


class PortfolioManagerTemplateListViewTestsFailure(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, self.org_user, _ = create_organization(self.user)
        self.client.login(**user_details)

    def tearDown(self):
        self.user.delete()
        self.org.delete()

    def test_template_list_interface_no_username(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-template-list"), json.dumps({"password": "nothing"}), content_type="application/json"
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing username"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("missing username", data["message"])

    def test_template_list_interface_no_password(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-template-list"),
            json.dumps({"username": "nothing"}),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing password"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("missing password", data["message"])

    @pm_skip_test_check
    def test_template_list_invalid_credentials(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-template-list"),
            json.dumps({"password": "nothing", "username": "nothing"}),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing template"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("Check credentials.", data["message"])


class PortfolioManagerTemplateListViewTestsSuccess(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, self.org_user, _ = create_organization(self.user)
        self.client.login(**user_details)

    @pm_skip_test_check
    def test_template_views(self):
        # if we get into this test, the PM_UN and PM_PW variables should be available
        # we'll still check of course
        pm_un = os.environ.get(PM_UN, False)  # noqa: PLW1508
        pm_pw = os.environ.get(PM_PW, False)  # noqa: PLW1508
        if not pm_un or not pm_pw:
            self.fail(f"Somehow PM test was initiated without {PM_UN} or {PM_PW} in the environment")

        # so now we'll make the call out to PM
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-template-list"),
            json.dumps({"username": pm_un, "password": pm_pw}),
            content_type="application/json",
        )
        # this kinda gets a little fragile here.
        # We can't really guarantee that the test account over on ESPM will stay exactly like it is the whole time
        # But we can try to at least test the "form" of the response to make sure it is what we expect
        # And if we ever break the stuff over on ESPM it should be clear what went wrong

        # at a minimum, we should have a successful login and response
        self.assertEqual(200, resp.status_code)

        # the body should come as json; if not, this will fail to parse I presume and fail this test
        body = resp.json()

        # body should represent the successful process
        self.assertTrue(body["status"])

        # templates should be present, and be a list
        self.assertIn("templates", body)
        self.assertIsInstance(body["templates"], list)

        # every object in that list should be a dictionary that contains a bunch of expected keys
        for row in body["templates"]:
            for expected_key in ["name", "display_name", "z_seed_child_row"]:
                self.assertIn(expected_key, row)

            # if it is a child (data request) row, the display name should be formatted
            # it is possible that a parent row could have the same "indentation", and that's fine, we don't assert there
            if row["z_seed_child_row"]:
                self.assertEqual("  -  ", row["display_name"][0:5])


class PortfolioManagerReportGenerationViewTestsFailure(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, self.org_user, _ = create_organization(self.user)
        self.client.login(**user_details)

    def test_report_interface_no_username(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"password": "nothing", "template": "nothing"}),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing username"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("missing username", data["message"])

    def test_report_interface_no_password(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"username": "nothing", "template": "nothing"}),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing password"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("missing password", data["message"])

    def test_report_interface_no_template(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"password": "nothing", "username": "nothing"}),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing template"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("missing template", data["message"])

    @pm_skip_test_check
    def test_report_invalid_credentials(self):
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps(
                {"password": "nothing", "username": "nothing", "template": {"id": 1, "name": "template_name", "z_seed_child_row": False}}
            ),
            content_type="application/json",
        )
        # resp should have status, message, and code = 400
        # status should be error
        # message should have "missing template"
        self.assertEqual(400, resp.status_code)
        data = resp.json()
        self.assertIn("status", data)
        self.assertIn("message", data)
        self.assertEqual("error", data["status"])
        self.assertIn("Check credentials.", data["message"])


class PortfolioManagerReportGenerationViewTestsSuccess(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Johnny",
            "last_name": "Energy",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, self.org_user, _ = create_organization(self.user)
        self.client.login(**user_details)

        # if we get into this test, the PM_UN and PM_PW variables should be available
        # we'll still check of course
        self.pm_un = os.environ.get(PM_UN, False)  # noqa: PLW1508
        self.pm_pw = os.environ.get(PM_PW, False)  # noqa: PLW1508
        if not self.pm_un or not self.pm_pw:
            self.fail(f"Somehow PM test was initiated without {PM_UN} or {PM_PW} in the environment")

    @pm_skip_test_check
    def test_report_generation_parent_template(self):
        parent_template = {
            "display_name": "SEED City Test Report",
            "name": "SEED City Test Report",
            "id": 1103344,
            "z_seed_child_row": False,
            "type": 0,
            "children": [],
            "pending": 0,
        }

        # so now we'll call out to PM to get a parent template report
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"username": self.pm_un, "password": self.pm_pw, "template": parent_template}),
            content_type="application/json",
        )

        # as usual, the first thing to test is really the status code of the response
        self.assertEqual(200, resp.status_code)

        # and we expect a json blob to come back
        body = resp.json()

        # the status flag should be successful
        self.assertEqual("success", body["status"])

        # we expect a list of properties to come back
        self.assertIn("properties", body)
        self.assertIsInstance(body["properties"], list)

        # then for each property, we expect some keys to come back, but if it has the property id, that should suffice
        for prop in body["properties"]:
            self.assertIn("portfolioManagerPropertyId", prop)

    @pm_skip_test_check
    def test_report_generation_empty_child_template(self):
        child_template = {
            "display_name": "  -  Data Request:SEED City Test Report April 24 2018",
            "name": "Data Request:SEED City Test Report April 24 2018",
            "id": 2097417,
            "subtype": 2,
            "z_seed_child_row": True,
            "hasChildrenRows": False,
            "type": 1,
            "children": [],
            "pending": 0,
        }

        # so now we'll call out to PM to get a child template report
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"username": self.pm_un, "password": self.pm_pw, "template": child_template}),
            content_type="application/json",
        )

        # this child template is empty over on PM, so it comes back as a 400
        self.assertEqual(400, resp.status_code)

        # still, we expect a json blob to come back
        body = resp.json()

        # the status flag should be error
        self.assertEqual("error", body["status"])

        # in this case, we expect a meaningful error message
        self.assertIn("message", body)
        self.assertIn("empty", body["message"])


class PortfolioManagerReportSinglePropertyUploadTest(TestCase):
    """Test case for downloading a report with a single building and saving
    it to SEED's Dataset upload api."""

    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**user_details)

        # create a dataset
        dataset_name = "test_dataset"
        response = self.client.post(
            reverse_lazy("api:v3:datasets-list") + "?organization_id=" + str(self.org.pk),
            data=json.dumps({"name": dataset_name}),
            content_type="application/json",
        )
        dataset = response.json()
        self.dataset_id = dataset["id"]

        self.pm_un = os.environ.get(PM_UN, False)  # noqa: PLW1508
        self.pm_pw = os.environ.get(PM_PW, False)  # noqa: PLW1508
        if not self.pm_un or not self.pm_pw:
            self.fail(f"Somehow PM test was initiated without {PM_UN} or {PM_PW} in the environment")

    @pm_skip_test_check
    def test_single_property_template_for_upload(self):
        # create a single ESPM property report with template
        template = {
            "children": [],
            "display_name": "SEED_Test - Single Property",
            "id": 5440635,
            "name": "SEED_Test - Single Property",
            "newReport": 0,
            "z_seed_child_row": 0,
        }

        report_response = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-report"),
            json.dumps({"username": self.pm_un, "password": self.pm_pw, "template": template}),
            content_type="application/json",
        )
        self.assertEqual(200, report_response.status_code)

        property_info = report_response.json()
        self.assertEqual(1, len(property_info["properties"]))
        self.assertIsInstance(property_info["properties"], list)

        # add report to SEED's dataset
        response = self.client.post(
            reverse_lazy("api:v3:upload-create-from-pm-import"),
            json.dumps({"properties": property_info["properties"], "import_record_id": self.dataset_id, "organization_id": self.org.pk}),
            content_type="application/json",
        )
        self.assertEqual(200, response.status_code)


class UploadViewSetPermission(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.root_property = self.property_factory.get_property(access_level_instance=self.root_level_instance)
        self.child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)

        self.import_record = ImportRecord.objects.create(
            owner=self.root_member_user,
            last_modified_by=self.root_member_user,
            super_organization=self.org,
            access_level_instance=self.org.root,
        )

    def test_create(self):
        filename = path.join(path.dirname(__file__), "data", "property_sample_data.json")
        with open(filename, "rb") as f:
            url = reverse_lazy("api:v3:upload-list")
            url += "?organization_id=" + str(self.org.id)
            url += "&import_record=" + str(self.import_record.id)
            params = {"file": f}

            self.login_as_child_member()
            response = self.client.post(url, data=params)
            assert response.status_code == 404

            self.login_as_root_member()
            response = self.client.post(url, data=params)
            assert response.status_code == 200

    def test_create_from_pm_import(self):
        url = reverse_lazy("api:v3:upload-create-from-pm-import")
        params = json.dumps({"properties": [], "import_record_id": self.import_record.pk, "organization_id": self.org.pk})

        self.login_as_child_member()
        response = self.client.post(url, params, content_type="application/json")
        assert response.status_code == 404

        self.login_as_root_member()
        response = self.client.post(url, params, content_type="application/json")
        assert response.status_code == 200


class PortfolioManagerSingleReportXSLX(TestCase):
    """Test downloading a single ESPM report in XSLX format."""

    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**user_details)

        self.pm_un = os.environ.get(PM_UN, False)  # noqa: PLW1508
        self.pm_pw = os.environ.get(PM_PW, False)  # noqa: PLW1508
        if not self.pm_un or not self.pm_pw:
            self.fail(f"Somehow PM test was initiated without {PM_UN} or {PM_PW} in the environment")

        self.output_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    @pm_skip_test_check
    def test_single_report_download(self):
        # PM ID 22178850 is a more complete test case with meter data
        pm_id = 22178850

        new_file = self.output_dir / f"single_property_{pm_id}.xlsx"

        pm = PortfolioManagerImport(self.pm_un, self.pm_pw)

        content = pm.return_single_property_report(pm_id)
        self.assertIsNotNone(content)
        with open(new_file, "wb") as file:
            file.write(content)

        self.assertTrue(new_file.exists())

        # TODO: load the xlsx file and ensure that it has the right tabs
        workbook = load_workbook(new_file)
        self.assertIn("Property", workbook.sheetnames)
        self.assertIn("Meters", workbook.sheetnames)
        self.assertIn("Meter Entries", workbook.sheetnames)

        # verify that the Property worksheet has the PM id in it
        self.assertTrue(str(pm_id) in str(list(workbook["Property"].values)))

    @pm_skip_test_check
    def test_single_report_view(self):
        pm_id = 22178850
        response = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-download", args=[pm_id]),
            json.dumps({"username": self.pm_un, "password": self.pm_pw}),
            content_type="application/json",
        )
        self.assertEqual(200, response.status_code)


class PortfolioManagerReportParsingTest(TestCase):
    """Test the parsing of the resulting PM XML file. This is only for the
    version 2 parsing"""

    def test_parse_pm_report(self):
        pm = PortfolioManagerImport("not_a_real_password", "not_a_real_password")
        xml_path = Path(__file__).parent.absolute() / "data" / "portfolio-manager-report.xml"
        with open(xml_path, encoding=locale.getpreferredencoding(False)) as file:
            content_object = xmltodict.parse(file.read(), dict_constructor=dict)

            success, properties = pm._parse_properties_v2(content_object)

            self.assertTrue(success)
            self.assertEqual(len(properties), 9)
            self.assertEqual(properties[0]["portfolioManagerPropertyId"], "22178843")
            self.assertIsNone(properties[0]["parentPropertyId"])
            self.assertEqual(properties[0]["propertyFloorAreaBuildingsAndParking"], "89250.0")


@pm_skip_test_check
class PortfolioManagerCustomDownloadTest(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**user_details)

        self.pm_un = os.environ.get(PM_UN)
        self.pm_pw = os.environ.get(PM_PW)
        if not self.pm_un or not self.pm_pw:
            self.fail(f"Somehow PM test was initiated without {PM_UN} or {PM_PW} in the environment")

    def test_generate_and_download_meter_data(self):
        # SetUp
        pm = PortfolioManagerImport(self.pm_un, self.pm_pw)
        ids = ["16731961"]
        start_date = datetime(2019, 1, 1)
        end_date = datetime(2019, 12, 31)

        # Action
        excel_b = pm.generate_and_download_meter_data(ids, start_date, end_date)

        # Assertion
        xl = pd.ExcelFile(BytesIO(excel_b))
        assert xl.sheet_names == ["Meters", "Meter Entries"]

        meters_df = pd.read_excel(xl, sheet_name="Meters", header=5)
        assert meters_df[["Portfolio Manager ID", "Portfolio Manager Meter ID"]].to_dict("records") == [
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290980},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290981},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291021},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291022},
        ]

        meter_readings_df = pd.read_excel(xl, sheet_name="Meter Entries", header=5)
        assert meter_readings_df["Portfolio Manager Meter ID"].value_counts().to_dict() == {110291021: 11, 110291022: 11}

    def test_custom_download(self):
        # SetUp
        ids = ["16731961"]

        # Action
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-meter-download"),
            json.dumps(
                {
                    "username": self.pm_un,
                    "password": self.pm_pw,
                    "property_ids": ids,
                    "start_date": "01/01/2019",
                    "end_date": "12/31/2019",
                }
            ),
            content_type="application/json",
        )

        # Assertion
        assert resp.status_code == 200, resp.content[:500]
        xl = pd.ExcelFile(BytesIO(resp.content))
        assert xl.sheet_names == ["Meters", "Meter Entries"]

        meters_df = pd.read_excel(xl, sheet_name="Meters", header=5)
        assert meters_df[["Portfolio Manager ID", "Portfolio Manager Meter ID"]].to_dict("records") == [
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290980},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290981},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291021},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291022},
        ]

        meter_readings_df = pd.read_excel(xl, sheet_name="Meter Entries", header=5)
        assert meter_readings_df["Portfolio Manager Meter ID"].value_counts().to_dict() == {110291021: 11, 110291022: 11}

    def test_custom_download_multiple(self):
        # SetUp
        ids = ["16731961", "22178849"]

        # Action
        resp = self.client.post(
            reverse_lazy("api:v3:portfolio_manager-meter-download"),
            json.dumps(
                {
                    "username": self.pm_un,
                    "password": self.pm_pw,
                    "property_ids": ids,
                    "start_date": "01/01/2019",
                    "end_date": "12/31/2019",
                }
            ),
            content_type="application/json",
        )

        # Assertion
        assert resp.status_code == 200, resp.content[:500]
        xl = pd.ExcelFile(BytesIO(resp.content))
        assert xl.sheet_names == ["Meters", "Meter Entries"]

        meters_df = pd.read_excel(xl, sheet_name="Meters", header=5)
        assert meters_df[["Portfolio Manager ID", "Portfolio Manager Meter ID"]].to_dict("records") == [
            {"Portfolio Manager ID": 22178849, "Portfolio Manager Meter ID": 139067336},
            {"Portfolio Manager ID": 22178849, "Portfolio Manager Meter ID": 139067339},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290980},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110290981},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291021},
            {"Portfolio Manager ID": 16731961, "Portfolio Manager Meter ID": 110291022},
        ]

        meter_readings_df = pd.read_excel(xl, sheet_name="Meter Entries", header=5)
        assert meter_readings_df["Portfolio Manager Meter ID"].value_counts().to_dict() == {
            139067336: 12,
            139067339: 12,
            110291021: 11,
            110291022: 11,
        }


class PortfolioManagerMeterDownloadDateTest(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **user_details)
        self.client.login(**user_details)
        self.body = {"username": "pm_user", "password": "pm_pass", "property_ids": ["16731961"]}

    @mock.patch("seed.views.v3.portfolio_manager.PortfolioManagerImport.generate_and_download_meter_data", return_value=b"excel")
    def test_meter_download_dates(self, mock_download):
        url = reverse_lazy("api:v3:portfolio_manager-meter-download")

        # dates that are not MM/DD/YYYY are rejected before contacting ESPM
        body = {**self.body, "start_date": "2019-01-01", "end_date": "2019-12-31"}
        resp = self.client.post(url, json.dumps(body), content_type="application/json")
        assert resp.status_code == 400
        assert resp.json() == {"status": "error", "message": "start_date and end_date must be formatted as MM/DD/YYYY"}
        mock_download.assert_not_called()

        body = {**self.body, "start_date": "01/01/2019", "end_date": "12/31/2019"}
        resp = self.client.post(url, json.dumps(body), content_type="application/json")
        assert resp.status_code == 200, resp.content[:500]
        assert resp.content == b"excel"
        mock_download.assert_called_once_with(["16731961"], datetime(2019, 1, 1), datetime(2019, 12, 31))
