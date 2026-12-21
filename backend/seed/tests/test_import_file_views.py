"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import copy
import json
import os
import pathlib
from ast import literal_eval
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse, reverse_lazy
from django.utils.timezone import get_current_timezone

from seed.building_sync.building_sync import BuildingSync
from seed.data_importer import tasks
from seed.data_importer.models import ImportFile, ImportRecord
from seed.data_importer.tests.util import FAKE_EXTRA_DATA, FAKE_MAPPINGS, FAKE_ROW
from seed.landing.models import SEEDUser as User
from seed.lib.mcm.reader import ROW_DELIMITER
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.models import Organization
from seed.models import (
    ASSESSED_RAW,
    DATA_STATE_MAPPING,
    DATA_STATE_MATCHING,
    GREEN_BUTTON,
    MERGE_STATE_NEW,
    MERGE_STATE_UNKNOWN,
    PORTFOLIO_METER_USAGE,
    PORTFOLIO_RAW,
    SEED_DATA_SOURCES,
    Column,
    DataLogger,
    InventoryGroup,
    Meter,
    MeterReading,
    PropertyState,
    PropertyView,
    System,
)
from seed.models.data_quality import DataQualityCheck
from seed.test_helpers.fake import FakeCycleFactory, FakePropertyFactory, FakePropertyStateFactory
from seed.tests.util import AccessLevelBaseTestCase, DataMappingBaseTestCase
from seed.utils.cache import get_cache_raw, get_task_result, new_task_result_id
from seed.utils.organizations import create_organization
from seed.views.v3.import_files import ImportFileViewSet, convert_first_five_rows_to_list

VALIDATION_API_URL = "https://buildingsync.net/api/validate"
DEFAULT_SCHEMA_VERSION = BuildingSync.BUILDINGSYNC_V2_0_0
DEFAULT_USE_CASE = "SEED"


class TestSensorViewSet(DataMappingBaseTestCase):
    def setUp(self):
        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)

        # For some reason, defaults weren't established consistently for each test.
        self.org.display_meter_units = Organization._default_display_meter_units.copy()
        self.org.save()
        self.client.login(**self.user_details)

        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        property_details = self.property_state_factory.get_details()
        property_details["organization_id"] = self.org.id

        # pm_property_ids must match those within example-monthly-meter-usage.xlsx
        self.pm_property_id_1 = "5766973"
        self.pm_property_id_2 = "5766975"

        property_details["pm_property_id"] = self.pm_property_id_1
        state_1 = PropertyState(**property_details)
        state_1.save()
        self.state_1 = PropertyState.objects.get(pk=state_1.id)

        property_details["pm_property_id"] = self.pm_property_id_2
        state_2 = PropertyState(**property_details)
        state_2.save()
        self.state_2 = PropertyState.objects.get(pk=state_2.id)

        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))

        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_1 = self.property_factory.get_property()
        self.property_2 = self.property_factory.get_property()

        self.property_view_1 = PropertyView.objects.create(property=self.property_1, cycle=self.cycle, state=self.state_1)
        self.property_view_2 = PropertyView.objects.create(property=self.property_2, cycle=self.cycle, state=self.state_2)

        self.import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )

        # This file has multiple tabs
        filename = "example-sensor-metadata.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        self.import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_METER_USAGE][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
        )

    def test_parsed_sensors_confirmation(self):
        url = reverse("api:v3:import_files-sensors-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        url += f"&view_id={self.property_view_1.id}"
        result = self.client.get(url)
        result_dict = literal_eval(result.content.decode("utf-8"))

        expectation = [
            {
                "display_name": "my charisma sensor",
                "type": "charisma",
                "location_description": "level C",
                "units": "finger guns",
                "column_name": "charisma_sensor_1",
                "description": "",
            },
            {
                "display_name": "my dex sensor",
                "type": "dex",
                "location_description": "???",
                "units": "cartwheels",
                "column_name": "dex_sensor_1",
                "description": "poof!",
            },
            {
                "display_name": "my cuteness sensor",
                "type": "cute",
                "location_description": "the heart",
                "units": "kisses",
                "column_name": "my_cuteness_sensor",
                "description": "",
            },
            {
                "display_name": "my coolness sensor",
                "type": "cool",
                "location_description": "",
                "units": "cigarettes",
                "column_name": "my_coolness_sensor",
                "description": "",
            },
            {
                "display_name": "my intelligence",
                "type": "intl",
                "location_description": "brain",
                "units": "opinions",
                "column_name": "intelligence_sensor",
                "description": "",
            },
        ]

        self.assertCountEqual(result_dict.get("proposed_imports"), expectation)


class TestMeterViewSet(DataMappingBaseTestCase):
    def setUp(self):
        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)

        # For some reason, defaults weren't established consistently for each test.
        self.org.display_meter_units = Organization._default_display_meter_units.copy()
        self.org.save()
        self.client.login(**self.user_details)

        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        property_details = self.property_state_factory.get_details()
        property_details["organization_id"] = self.org.id

        # pm_property_ids must match those within example-monthly-meter-usage.xlsx
        self.pm_property_id_1 = "5766973"
        self.pm_property_id_2 = "5766975"

        property_details["pm_property_id"] = self.pm_property_id_1
        state_1 = PropertyState(**property_details)
        state_1.save()
        self.state_1 = PropertyState.objects.get(pk=state_1.id)

        property_details["pm_property_id"] = self.pm_property_id_2
        state_2 = PropertyState(**property_details)
        state_2.save()
        self.state_2 = PropertyState.objects.get(pk=state_2.id)

        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))

        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_1 = self.property_factory.get_property()
        self.property_2 = self.property_factory.get_property()

        self.property_view_1 = PropertyView.objects.create(property=self.property_1, cycle=self.cycle, state=self.state_1)
        self.property_view_2 = PropertyView.objects.create(property=self.property_2, cycle=self.cycle, state=self.state_2)

        self.import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )

        # This file has multiple tabs
        filename = "example-pm-monthly-meter-usage.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        self.import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_METER_USAGE][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
        )

    def test_parsed_meters_confirmation_verifies_energy_type_and_units(self):
        url = reverse("api:v3:import_files-pm-meters-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        result = self.client.get(url)
        result_dict = result.json()

        expectation = [
            {
                "parsed_type": "Electric - Grid",
                "parsed_unit": "kBtu (thousand Btu)",
            },
            {
                "parsed_type": "Natural Gas",
                "parsed_unit": "kBtu (thousand Btu)",
            },
        ]

        self.assertCountEqual(result_dict.get("validated_type_units"), expectation)

    def test_parsed_meters_confirmation_verifies_energy_type_and_units_and_ignores_invalid_types_and_units(self):
        filename = "example-pm-monthly-meter-usage-with-unknown-types-and-units.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file_with_invalids = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_METER_USAGE][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
        )

        url = reverse("api:v3:import_files-pm-meters-preview", kwargs={"pk": import_file_with_invalids.id})
        url += f"?organization_id={self.org.pk}"
        result = self.client.get(url)
        result_dict = result.json()

        expectation = [
            {
                "parsed_type": "Electric - Grid",
                "parsed_unit": "kBtu (thousand Btu)",
            },
            {
                "parsed_type": "Natural Gas",
                "parsed_unit": "kBtu (thousand Btu)",
            },
        ]

        self.assertCountEqual(result_dict.get("validated_type_units"), expectation)

    def test_parsed_meters_confirmation_returns_pm_property_ids_and_corresponding_incoming_counts(self):
        url = reverse("api:v3:import_files-pm-meters-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        result = self.client.get(url)
        result_dict = result.json()

        expectation = [
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-0",
                "type": "Electric - Grid",
                "incoming": 2,
            },
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-1",
                "type": "Natural Gas",
                "incoming": 2,
            },
            {
                "property_id": self.property_2.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766975",
                "source_id": "5766975-0",
                "type": "Electric - Grid",
                "incoming": 2,
            },
            {
                "property_id": self.property_2.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766975",
                "source_id": "5766975-1",
                "type": "Natural Gas",
                "incoming": 2,
            },
        ]

        self.assertCountEqual(result_dict.get("proposed_imports"), expectation)

    def test_parsed_meters_confirmation_also_verifies_cost_type_and_units_and_counts(self):
        filename = "example-pm-monthly-meter-usage-2-cost-meters.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        cost_import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_METER_USAGE][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
        )

        url = reverse("api:v3:import_files-pm-meters-preview", kwargs={"pk": cost_import_file.id})
        url += f"?organization_id={self.org.pk}"
        result = self.client.get(url)
        result_dict = result.json()

        validated_type_units = [
            {
                "parsed_type": "Electric - Grid",
                "parsed_unit": "kBtu (thousand Btu)",
            },
            {
                "parsed_type": "Natural Gas",
                "parsed_unit": "kBtu (thousand Btu)",
            },
            {
                "parsed_type": "Cost",
                "parsed_unit": "US Dollars",
            },
        ]

        self.assertCountEqual(result_dict.get("validated_type_units"), validated_type_units)

        proposed_imports = [
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-0",
                "type": "Electric - Grid",
                "incoming": 2,
            },
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-1",
                "type": "Natural Gas",
                "incoming": 2,
            },
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-0",
                "type": "Cost",
                "incoming": 2,
            },
            {
                "property_id": self.property_1.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766973",
                "source_id": "5766973-1",
                "type": "Cost",
                "incoming": 2,
            },
            {
                "property_id": self.property_2.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766975",
                "source_id": "5766975-0",
                "type": "Electric - Grid",
                "incoming": 2,
            },
            {
                "property_id": self.property_2.id,
                "system_id": None,
                "cycles": self.cycle.name,
                "pm_property_id": "5766975",
                "source_id": "5766975-1",
                "type": "Natural Gas",
                "incoming": 2,
            },
        ]

        self.assertCountEqual(result_dict.get("proposed_imports"), proposed_imports)

        # Verify this works for Org with CAN thermal conversions
        self.org.thermal_conversion_assumption = Organization.CAN
        self.org.save()

        can_result = self.client.get(url)
        can_result_dict = can_result.json()

        validated_type_units[2] = {
            "parsed_type": "Cost",
            "parsed_unit": "CAN Dollars",
        }

        self.assertCountEqual(can_result_dict.get("validated_type_units"), validated_type_units)

    def test_green_button_parsed_meters_confirmation_returns_a_green_button_id_incoming_counts_and_parsed_type_units_and_saves_property_id_to_file_cache(
        self,
    ):
        filename = "example-GreenButton-data.xml"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        xml_import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[GREEN_BUTTON][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
        )

        url = reverse("api:v3:import_files-greenbutton-meters-preview", kwargs={"pk": xml_import_file.id})
        url += f"?organization_id={self.org.pk}&view_id={self.property_view_1.id}"
        result = self.client.get(url)
        result_dict = result.json()

        proposed_imports = [
            {
                "source_id": "409483",
                "property_id": self.property_1.id,
                "system_id": None,
                "type": "Electric - Grid",
                "incoming": 2,
            },
        ]

        validated_type_units = [
            {
                "parsed_type": "Electric - Grid",
                "parsed_unit": "Wh (Watt-hours)",
            },
        ]

        self.assertEqual(result_dict["proposed_imports"], proposed_imports)
        self.assertEqual(result_dict["validated_type_units"], validated_type_units)

        refreshed_import_file = ImportFile.objects.get(pk=xml_import_file.id)
        self.assertEqual(refreshed_import_file.matching_results_data, {"property_id": self.property_view_1.property_id, "system_id": None})

    def test_green_button_preview_of_unparsable_file(self):
        for content, error in (
            (b"<!DOCTYPE feed [<!ATTLIST entry a CDATA 'x'>]><feed><entry/></feed>", "XML DTD/DOCTYPE declarations are not allowed"),
            (b"<feed><entry>", "no element found: line 1, column 13"),
            (b"<r/>", "The file is not a Green Button feed"),
        ):
            with self.subTest(error=error):
                xml_import_file = ImportFile.objects.create(
                    import_record=self.import_record,
                    source_type=SEED_DATA_SOURCES[GREEN_BUTTON][1],
                    uploaded_filename="greenbutton.xml",
                    file=SimpleUploadedFile(name="greenbutton.xml", content=content),
                    cycle=self.cycle,
                )

                url = reverse("api:v3:import_files-greenbutton-meters-preview", kwargs={"pk": xml_import_file.id})
                result = self.client.get(url, {"organization_id": self.org.pk, "view_id": self.property_view_1.id})
                self.assertEqual(result.status_code, 400)
                self.assertEqual(result.json()["message"], f"Could not parse the Green Button file: {error}")

    def test_parsed_meters_confirmation_returns_unlinkable_pm_property_ids(self):
        PropertyState.objects.all().delete()

        url = reverse("api:v3:import_files-pm-meters-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        result = self.client.get(url)
        result_dict = result.json()

        expectation = [
            {
                "portfolio_manager_id": "5766973",
            },
            {
                "portfolio_manager_id": "5766975",
            },
        ]

        self.assertCountEqual(result_dict.get("unlinkable_pm_ids"), expectation)


def date_out_of_range_xlsx():
    """returns an .xlsx file with a date after 9999, which Excel can't show"""
    workbook = openpyxl.Workbook()
    workbook.active.append(["Date"])
    workbook.active.append([5487001])
    workbook.active["A2"].number_format = "yyyy-mm-dd"
    data = BytesIO()
    workbook.save(data)
    return data.getvalue()


def first_five_rows_helper(headers, raw_data):
    save_format = "\n".join([ROW_DELIMITER.join(row) for row in raw_data])
    expected = [dict(zip(headers, row, strict=False)) for row in raw_data]
    return save_format, expected


class DataImporterViewTests(DataMappingBaseTestCase):
    """
    Tests of the data_importer views (and the objects they create).
    """

    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_user(email="test_user@demo.com", **user_details)
        self.org, _, _ = create_organization(self.user, "my org")
        self.client.login(**user_details)

    def test_upload_of_unreadable_spreadsheet(self):
        import_record = ImportRecord.objects.create(super_organization=self.org, access_level_instance=self.org.root)
        url = reverse_lazy("api:v3:upload-list") + f"?organization_id={self.org.id}&import_record={import_record.id}"
        response = self.client.post(url, {"file": SimpleUploadedFile("dates.xlsx", date_out_of_range_xlsx())})

        self.assertEqual(response.status_code, 400)
        self.assertIn("outside the limits for dates", response.json()["message"])
        self.assertFalse(ImportFile.objects.filter(import_record=import_record).exists())

    def test_get_raw_column_names(self):
        """Make sure we get column names back in a format we expect."""
        import_record = ImportRecord.objects.create(super_organization=self.org, access_level_instance=self.org.root)
        expected_raw_columns = ["tax id", "name", "etc."]
        expected_saved_format = ROW_DELIMITER.join(expected_raw_columns)
        import_file = ImportFile.objects.create(import_record=import_record, cached_first_row=expected_saved_format)

        # Just make sure we were saved correctly
        self.assertEqual(import_file.cached_first_row, expected_saved_format)

        url = reverse_lazy("api:v3:import_files-raw-column-names", args=[import_file.pk])
        resp = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")

        body = json.loads(resp.content)

        self.assertEqual(body.get("raw_columns", []), expected_raw_columns)

    def test_get_first_five_rows(self):
        """Make sure we get our first five rows back correctly."""
        import_record = ImportRecord.objects.create(super_organization=self.org, access_level_instance=self.org.root)
        expected_raw_columns = ["tax id", "name", "etc."]
        expected_raw_rows = [
            ["02023", "12 Jefferson St.", "etc."],
            ["12433", "23 Washington St.", "etc."],
            ["04422", "4 Adams St.", "etc."],
        ]

        expected = [dict(zip(expected_raw_columns, row, strict=False)) for row in expected_raw_rows]
        expected_saved_format = "\n".join([ROW_DELIMITER.join(row) for row in expected_raw_rows])
        import_file = ImportFile.objects.create(
            import_record=import_record,
            cached_first_row=ROW_DELIMITER.join(expected_raw_columns),
            cached_second_to_fifth_row=expected_saved_format,
        )

        # Just make sure we were saved correctly
        self.assertEqual(import_file.cached_second_to_fifth_row, expected_saved_format)

        url = reverse_lazy("api:v3:import_files-first-five-rows", args=[import_file.pk])
        resp = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")

        body = json.loads(resp.content)

        self.assertEqual(body.get("first_five_rows", []), expected)

    def test_get_first_five_rows_simple(self):
        header = ["id", "name", "etc"]
        raw_data = [
            ["1", "test_1", "simple"],
            ["2", "test_2", "example"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)
        self.assertEqual(converted, expected)

    def test_get_first_five_rows_newline_middle(self):
        header = ["id", "name", "etc"]
        raw_data = [
            ["1", "test\nmiddle", "new"],
            ["2", "test_2", "single"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)
        self.assertEqual(converted, expected)

    def test_get_first_five_rows_newline_end(self):
        header = ["id", "name", "etc"]
        raw_data = [
            ["1", "test_1", "new\nat_end"],
            ["2", "test_2", "single"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)
        self.assertEqual(converted, expected)

    def test_get_first_five_rows_newline_various(self):
        header = ["id", "name", "etc"]
        raw_data = [
            ["1", "test_1", "new\n\nat_end\n\n"],
            ["2", "test_2", "single\nat_end_too\n"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)
        self.assertEqual(converted, expected)

    def test_get_first_five_rows_newline_should_work(self):
        """
        This test shows where this logic breaks down. There is no other way around this issue
        unless we move away from the |#*#| syntax and store it in a more supported CSV format
        syntax with quotes and escape characters
        :return:
        """
        header = ["id", "name", "etc"]
        raw_data = [
            ["1", "test_1", "new\n\nat_end\n\n"],
            ["2\nThisBreaksMe", "test_2", "single\nat_end_too\n"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)

        # This test passes as it is the expected behavior, even though it is wrong.
        # the ID of row 2 should be 2\nThisBreaksMe, but the convert_first_five_to_list does
        # not know that the crlf was part of the field and not the line break.
        self.assertNotEqual(converted, expected)

    def test_get_first_five_rows_one_column(self):
        header = ["id"]
        raw_data = [
            ["1"],
            ["2"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)
        self.assertEqual(converted, expected)

    def test_get_first_five_rows_one_column_with_crlf(self):
        header = ["id"]
        raw_data = [
            ["1"],
            ["2\nshould_be_the_id"],
        ]
        save_format, expected = first_five_rows_helper(header, raw_data)
        converted = convert_first_five_rows_to_list(header, save_format)

        # This test fails on purpose because the format of the first five rows will not
        # support this use case.
        self.assertNotEqual(converted, expected)

    def test_get_check_for_meters_tab_returns_true_when_meter_entries_tab_present(self):
        # create import file record with Meter Entries tab
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "example-pm-monthly-meter-usage.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-check-meters-tab-exists", args=[import_file.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)

        # verify return true
        body = json.loads(response.content)
        self.assertEqual(body.get("data"), True)

    def test_get_check_for_meters_tab_returns_true_when_monthly_usage_tab_present(self):
        # create import file record with Meter Entries tab
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "example-data-request-response.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-check-meters-tab-exists", args=[import_file.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)

        # verify return true
        body = json.loads(response.content)
        self.assertEqual(body.get("data"), True)

    def test_get_check_for_meters_tab_returns_true_when_monthly_usage_tab_present_new_format(self):
        # create import file record with Meter Entries tab
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "example-data-request-response-new-format.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-check-meters-tab-exists", args=[import_file.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)

        # verify return true
        body = json.loads(response.content)
        self.assertEqual(body.get("data"), True)

    def test_get_check_for_meters_tab_returns_false(self):
        # create import file record without either a Meter Entries or a Monthly Usage tab
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "portfolio-manager-sample.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-check-meters-tab-exists", args=[import_file.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)

        # verify return false
        body = json.loads(response.content)
        self.assertEqual(body.get("data"), False)

    def test_get_check_for_meters_tab_returns_false_when_not_xlsx(self):
        # create import file record that's not an xlsx
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "san-jose-test-taxlots.csv"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-check-meters-tab-exists", args=[import_file.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)

        # verify return false
        body = json.loads(response.content)
        self.assertEqual(body.get("data"), False)

    def test_post_reuse_inventory_file_for_meters_creates_new_import_file_based_on_the_same_file_and_returns_the_new_id(self):
        # create import file record with Meter Entries tab
        import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )
        filename = "example-pm-monthly-meter-usage.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        import_file = ImportFile.objects.create(
            import_record=import_record,
            uploaded_filename=filename,
            mapping_done=True,
            source_type=SEED_DATA_SOURCES[ASSESSED_RAW][1],
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
        )

        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-reuse-inventory-file-for-meters") + "?organization_id=" + str(self.org.id)
        response = self.client.post(url, data=json.dumps({"import_file_id": import_file.id}), content_type="application/json")

        # check that the new and old file reference the same 'file'
        newest_import_file = ImportFile.objects.order_by("-id").first()
        body = json.loads(response.content)

        self.assertEqual(body.get("import_file_id"), newest_import_file.id)
        self.assertEqual(import_file.file, newest_import_file.file)


class TestDataImportViewWithCRLF(DataMappingBaseTestCase):
    """Tests for dealing with SEED related tasks for mapping data."""

    def setUp(self):
        filename = getattr(self, "filename", "portfolio-manager-sample-with-crlf.xlsx")
        import_file_source_type = PORTFOLIO_RAW
        self.fake_mappings = FAKE_MAPPINGS["portfolio"]
        self.fake_extra_data = FAKE_EXTRA_DATA
        self.fake_row = FAKE_ROW
        selfvars = self.set_up(import_file_source_type)
        self.user, self.org, self.import_file, self.import_record, self.cycle = selfvars
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()

    def test_cached_first_row_order(self):
        """Tests to make sure the first row is saved in the correct order.
        It should be the order of the headers in the original file."""

        tasks.save_raw_data(self.import_file.pk)

        # reload the import file
        self.import_file = ImportFile.objects.get(pk=self.import_file.pk)
        first_row = self.import_file.cached_first_row
        expected_first_row = "Property Id|#*#|Property Name|#*#|Year Ending|#*#|Property Notes|#*#|Address 1|#*#|Address 2|#*#|City|#*#|State/Province|#*#|Postal Code|#*#|Year Built|#*#|ENERGY STAR Score|#*#|Site EUI (kBtu/ft2)|#*#|Total GHG Emissions (MtCO2e)|#*#|Weather Normalized Site EUI (kBtu/ft2)|#*#|National Median Site EUI (kBtu/ft2)|#*#|Source EUI (kBtu/ft2)|#*#|Weather Normalized Source EUI (kBtu/ft2)|#*#|Parking - Gross Floor Area (ft2)|#*#|Organization|#*#|Generation Date|#*#|Release Date"
        self.assertEqual(first_row, expected_first_row)

        # setup the API access
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.client.login(**user_details)

        url = reverse_lazy("api:v3:import_files-first-five-rows", args=[self.import_file.pk])
        resp = self.client.get(url, {"organization_id": self.org.pk}, content_type="application/json")
        body = json.loads(resp.content)
        self.assertEqual(body["status"], "success", body)
        self.assertEqual(len(body["first_five_rows"]), 5)

        expected_property_notes = "These are property notes:\n- Nice building\n- Large atrium\n- Extra crlf here"
        self.assertEqual(body["first_five_rows"][0]["Property Notes"], expected_property_notes)


class DeleteFileViewTests(DataMappingBaseTestCase):
    """
    Tests of the SEED Building Detail page
    """

    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user, "test-organization-a")
        self.org_2, _, _ = create_organization()

        self.import_record = ImportRecord.objects.create(owner=self.user, super_organization=self.org, access_level_instance=self.org.root)
        self.import_record_2 = ImportRecord.objects.create(
            owner=self.user, super_organization=self.org_2, access_level_instance=self.org.root
        )
        self.import_file_1 = ImportFile.objects.create(import_record=self.import_record)
        self.import_file_2 = ImportFile.objects.create(import_record=self.import_record_2)

        self.client.login(**user_details)

    def test_delete_file_no_perms(self):
        """tests the delete_file request invalid request"""
        url = reverse("api:v3:import_files-detail", args=[self.import_file_2.pk])
        response = self.client.delete(
            url + "?organization_id=" + str(self.org.pk),
            content_type="application/json",
        )
        json_string = response.content
        data = json.loads(json_string)

        # assert
        self.assertEqual(data.get("status"), "error")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ImportFile.objects.all().count(), 2)

    def test_delete_file_wrong_org(self):
        """tests the delete_file request with wrong org"""
        url = reverse("api:v3:import_files-detail", args=[self.import_file_2.pk])
        response = self.client.delete(
            url + "?organization_id=" + str(self.org_2.pk),
            content_type="application/json",
        )
        json_string = response.content
        data = json.loads(json_string)

        # assert
        self.assertEqual(data.get("status"), "error")
        self.assertEqual(ImportFile.objects.all().count(), 2)


class TestViewsMatching(DataMappingBaseTestCase):
    def setUp(self):
        data_importer_data_dir = os.path.join(os.path.dirname(__file__), "..", "data_importer", "tests", "data")
        filename = getattr(self, "filename", "example-data-properties.xlsx")
        self.fake_mappings = copy.copy(FAKE_MAPPINGS["portfolio"])
        selfvars = self.set_up(ASSESSED_RAW)
        self.user, self.org, self.import_file, self.import_record, self.cycle = selfvars
        filepath = os.path.join(data_importer_data_dir, filename)
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()
        tasks.save_raw_data(self.import_file.pk)
        Column.create_mappings(self.fake_mappings, self.org, self.user, self.import_file.id)
        tasks.map_data(self.import_file.pk)
        tasks.geocode_and_match_buildings_task(self.import_file.id)

        # import second file that is currently the same, but should be slightly different
        filename_2 = getattr(self, "filename", "example-data-properties-small-changes.xlsx")
        _, self.import_file_2 = self.create_import_file(self.user, self.org, self.cycle)
        filepath = os.path.join(data_importer_data_dir, filename_2)
        self.import_file_2.file = SimpleUploadedFile(name=filename_2, content=pathlib.Path(filepath).read_bytes())
        self.import_file_2.save()

        tasks.save_raw_data(self.import_file_2.pk)
        Column.create_mappings(self.fake_mappings, self.org, self.user, self.import_file_2.id)
        tasks.map_data(self.import_file_2.pk)
        tasks.geocode_and_match_buildings_task(self.import_file_2.id)

        # for api tests
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.client.login(**user_details)

    def test_get_mapping_results_returns_numbers_for_unitted_values(self):
        url = reverse("api:v3:import_files-mapping-results", args=[self.import_file.pk])
        url += f"?organization_id={self.org.pk}"
        resp = self.client.post(url, content_type="application/json")

        self.assertEqual(200, resp.status_code)
        unique_id = json.loads(resp.content)["unique_id"]
        mapped_property, _ = get_task_result(unique_id)

        unitted_column_names = ["gross_floor_area", "site_eui"]
        for column_name, val in mapped_property.items():
            for unitted_column_name in unitted_column_names:
                if column_name.startswith(unitted_column_name):
                    self.assertTrue(isinstance(val, (float, int)))

    # def test_use_description_updated(self):
    #     """
    #     Most of the buildings will match, except the ones that haven't changed.
    #         124 Mainstreet
    #
    #     TODO: There's an error with automatic matching of 93029 Wellington Blvd - College/University
    #     TODO: There are significant issues with the matching here!
    #     """
    #     state_ids = list(
    #         PropertyView.objects.filter(cycle=self.cycle).select_related('state').values_list(
    #             'state_id', flat=True))
    #     self.assertEqual(len(state_ids), 14)
    #
    #     property_states = PropertyState.objects.filter(id__in=state_ids)
    #     # Check that the use descriptions have been updated to the new ones
    #     # expected = ['Bar', 'Building', 'Club', 'Coffee House',
    #     #             'Daycare', 'Diversity Building', 'House', 'Multifamily Housing',
    #     #             'Multistorys', 'Pizza House', 'Residence', 'Residence', 'Residence',
    #     #             'Swimming Pool']
    #
    #     # print(sorted([p.use_description for p in property_states]))
    #     results = sorted([p.use_description for p in property_states])
    #     self.assertTrue('Bar' in results)
    #     self.assertTrue('Building' in results)
    #     self.assertTrue('Club' in results)
    #     self.assertTrue('Coffee House' in results)
    #
    #     logs = PropertyAuditLog.objects.filter(state_id__in=state_ids)
    #     self.assertEqual(logs.count(), 14)
    #
    # def test_get_filtered_mapping_results_date(self):
    #     url = reverse("api:v3:import_files-filtered-mapping-results", args=[self.import_file.pk])
    #     resp = self.client.post(
    #         url, data=json.dumps({"organization_id": self.org.id}), content_type='application/json'
    #     )
    #
    #     body = json.loads(resp.content)
    #     for prop in body['properties']:
    #         if prop['custom_id_1'] == '1':
    #             self.assertEqual(body['properties'][0]['recent_sale_date'], '1888-01-05T08:00:00')
    #         if prop['custom_id_1'] == '4':
    #             self.assertEqual(body['properties'][1]['recent_sale_date'], '2017-01-05T08:00:00')
    #         if prop['custom_id_1'] == '6':
    #             self.assertEqual(body['properties'][2]['recent_sale_date'], None)
    #
    # def test_get_filtered_mapping_results(self):
    #     url = reverse("api:v3:import_files-filtered-mapping-results", args=[self.import_file_2.pk])
    #     resp = self.client.post(
    #         url, data=json.dumps({"get_coparents": True}), content_type='application/json'
    #     )
    #
    #     body = json.loads(resp.content)
    #
    #     # spot check the results
    #     expected = {
    #         "lot_number": "1552813",
    #         "extra_data": {
    #             "data_007": "a"
    #         },
    #         "coparent": {
    #             "lot_number": "1552813",
    #             "owner_email": "ULLC@gmail.com",
    #             "year_ending": "2015-12-31",
    #             "owner": "U LLC",
    #             "site_eui": 125.0,
    #             "custom_id_1": "1",
    #             "city": "Rust",
    #             "property_notes": "Case A-1: 1 Property, 1 Tax Lot",
    #             "pm_property_id": "2264",
    #             "use_description": "Hotel",
    #             "gross_floor_area": 12555.0,
    #             "owner_telephone": "213-852-1238",
    #             "energy_score": 75,
    #             "address_line_1": "50 Willow Ave SE"
    #         },
    #         "matched": True
    #     }
    #
    #     # find lot number 1552813 in body['properties']
    #     found_prop = [k for k in body['properties'] if k['lot_number'] == '1552813']
    #     self.assertEqual(len(found_prop), 1)
    #
    #     found_prop = found_prop[0]
    #     del found_prop['id']
    #     del found_prop['coparent']['id']
    #     self.assertEqual(body['status'], 'success')
    #     self.assertEqual(len(body['tax_lots']), 12)
    #     self.assertEqual(len(body['properties']), 14)
    #     self.assertEqual(expected['lot_number'], found_prop['lot_number'])
    #     self.assertEqual(expected['matched'], found_prop['matched'])
    #     self.assertDictContainsSubset(expected['coparent'], found_prop['coparent'])
    #
    # def test_get_coparents(self):
    #     # get a specific test case with coparents
    #     property_state = PropertyState.objects.filter(
    #         use_description='Pizza House',
    #         import_file_id=self.import_file_2,
    #         data_state__in=[DATA_STATE_MAPPING, DATA_STATE_MATCHING],
    #         merge_state__in=[MERGE_STATE_UNKNOWN, MERGE_STATE_NEW]
    #     ).first()
    #
    #     vs = ImportFileViewSet()
    #     fields = ['id', 'extra_data', 'lot_number', 'use_description']
    #
    #     coparents = vs.has_coparent(property_state.id, 'properties')
    #     expected = {
    #         'lot_number': '11160509',
    #         'gross_floor_area': 23543.0,
    #         'owner_telephone': '213-546-9755',
    #         'energy_score': 63,
    #         'use_description': 'Retail',
    #     }
    #     self.assertDictContainsSubset(expected, coparents)

    def test_unmatch(self):
        # unmatch a specific entry
        property_state = PropertyState.objects.filter(
            use_description="Club",
            import_file_id=self.import_file_2,
            data_state__in=[DATA_STATE_MAPPING, DATA_STATE_MATCHING],
            merge_state__in=[MERGE_STATE_UNKNOWN, MERGE_STATE_NEW],
        ).first()

        vs = ImportFileViewSet()

        # get the coparent of the 'Club' to get the ID
        coparents = vs.has_coparent(property_state.id, "properties")

        # verify that the coparent id is not part of the view
        prop = PropertyView.objects.filter(cycle=self.cycle, state__id=coparents["id"])
        self.assertFalse(prop.exists())

        # TODO: Alex, this seems to not work with the notes causing validation errors. I can't figure out why
        # but am punting for now until after your merge capability is finished.

        # data = {
        #     "inventory_type": "properties",
        #     "state_id": property_state.id,
        #     "coparent_id": coparents['id']
        # }
        # url = reverse("api:v3:import_files-unmatch", args=[self.import_file_2.pk])
        # resp = self.client.post(
        #     url, data=json.dumps(data), content_type='application/json'
        # )
        # body = json.loads(resp.content)
        # self.assertEqual(body['status'], 'success')
        #
        # # verify that the coparent id is now in the view
        # self.assertTrue(prop.exists())

    def test_verify_data_type_mapping(self):
        self.assertEqual(self.import_file.mapping_error_messages, None)
        url = reverse("api:v3:import_files-verify-data-type-mapping", args=[self.import_file.pk])
        url += f"?organization_id={self.org.pk}"
        resp = self.client.post(url, content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        # request modifies import_file
        self.import_file.refresh_from_db()
        exp_errs = "Blank values detected in columns: [ ENERGY STAR Score, Gross Floor Area, Recent Sale Date ]. Review import file for data type mismatches or click Save Mappings to import as displayed below."
        self.assertEqual(self.import_file.mapping_error_messages, exp_errs)


class TestImportFileViewSetPermissions(AccessLevelBaseTestCase, DataMappingBaseTestCase):
    def setUp(self):
        super().setUp()

        self.import_record = ImportRecord.objects.create(
            owner=self.root_owner_user,
            super_organization=self.org,
            access_level_instance=self.org.root,
        )
        self.import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type="Assessed Raw",
            mapping_done=True,
            cached_first_row=ROW_DELIMITER.join(["name", "address", "year built", "building id"]),
        )
        data_importer_data_dir = os.path.join(os.path.dirname(__file__), "..", "data_importer", "tests", "data")
        filename = getattr(self, "filename", "example-data-properties.xlsx")
        filepath = os.path.join(data_importer_data_dir, filename)
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()

        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.root_owner_user)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))

        property_details = self.property_state_factory.get_details()
        property_details["organization_id"] = self.org.id
        self.pm_property_id = "5766973"
        property_details["pm_property_id"] = self.pm_property_id
        self.state = PropertyState(**property_details)
        self.state.save()

        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property = self.property_factory.get_property()
        self.property_view = PropertyView.objects.create(property=self.property, cycle=self.cycle, state=self.state)

    def test_import_file_retrieve(self):
        url = reverse("api:v3:import_files-detail", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        # root users can get import file
        self.login_as_root_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_check_meters_tab_exists(self):
        url = reverse("api:v3:import_files-check-meters-tab-exists", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_reuse_inventory_file_for_meters(self):
        # hit endpoint with record ID
        url = reverse_lazy("api:v3:import_files-reuse-inventory-file-for-meters") + "?organization_id=" + str(self.org.id)
        data = json.dumps({"import_file_id": self.import_file.id})

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, data=data, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, data=data, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_first_five_rows(self):
        tasks.save_raw_data(self.import_file.pk)
        url = reverse_lazy("api:v3:import_files-first-five-rows", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_raw_column_names(self):
        url = reverse_lazy("api:v3:import_files-raw-column-names", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_mapping_results_task_without_the_import_file(self):
        # e.g., an import file deleted after the task was started
        progress_data = ProgressData(func_name="mapping_results", unique_id=new_task_result_id(self.org.id), organization_id=self.org.id)
        args = {"import_file_id": -1, "inventory_type": "all", "org_id": self.org.id, "progress_key": progress_data.key}

        tasks.mapping_results_task(args)

        result = ProgressData.from_key(progress_data.key).result()
        assert (result["status"], result["progress"], result["message"]) == ("error", 100, "Could not find import file with pk=-1")

    def test_import_file_mapping_results(self):
        url = reverse_lazy("api:v3:import_files-mapping-results", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200
        cache_entry_url = reverse("api:v3:cache_entries-detail", args=[response.json()["unique_id"]]) + f"?organization_id={self.org.id}"
        response = self.client.get(cache_entry_url)
        assert response.status_code == 200
        assert set(response.json()) == {"status", "properties", "tax_lots"}

        # child user cannot, including the root user's results
        self.login_as_child_member()
        response = self.client.post(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404
        response = self.client.get(cache_entry_url)
        assert response.status_code == 404

    def test_import_file_pm_meters_preview(self):
        filename = "example-pm-monthly-meter-usage.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()
        url = reverse_lazy("api:v3:import_files-pm-meters-preview", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_sensor_readings_preview(self):
        filename = "example-sensor-readings.csv"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()
        url = reverse_lazy("api:v3:import_files-sensor-readings-preview", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_sensors_preview(self):
        filename = "example-sensor-metadata.xlsx"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()
        url = reverse("api:v3:import_files-sensors-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        url += f"&view_id={self.property_view.id}"

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_greenbutton_meters_preview(self):
        filename = "example-GreenButton-data.xml"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()
        url = reverse("api:v3:import_files-greenbutton-meters-preview", kwargs={"pk": self.import_file.id})
        url += f"?organization_id={self.org.pk}"
        url += f"&view_id={self.property_view.id}"

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_destroy(self):
        url = reverse("api:v3:import_files-detail", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        # child user cannot
        self.login_as_child_member()
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 404

        # root users can get import file
        self.login_as_root_member()
        response = self.client.delete(url, content_type="application/json")
        assert response.status_code == 200

    def test_import_file_mapping_done(self):
        url = reverse("api:v3:import_files-mapping-done", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_matching_and_geocoding_results(self):
        url = reverse_lazy("api:v3:import_files-matching-and-geocoding-results", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_mapping_suggestions(self):
        url = reverse_lazy("api:v3:import_files-mapping-suggestions", args=[self.import_file.pk])

        # root users can
        self.login_as_root_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.get(url, {"organization_id": self.org.id}, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_start_save_data(self):
        url = reverse_lazy("api:v3:import_files-start-save-data", args=[self.import_file.pk])
        data = json.dumps({"cycle_id": self.cycle.id, "organization_id": self.org.id})

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_start_data_quality_checks(self):
        url = reverse_lazy("api:v3:import_files-start-data-quality-checks", args=[self.import_file.pk])
        data = json.dumps({"cycle_id": self.cycle.id, "organization_id": self.org.id})
        self.state.import_file = self.import_file
        self.state.data_state = DATA_STATE_MAPPING
        self.state.save(update_fields=["import_file", "data_state"])

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 200
        assert response.json()["progress"]["status"] == "success"
        assert get_cache_raw(DataQualityCheck.cache_key(self.import_file.pk, self.org.id)) is not None

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_data_quality_results(self):
        url = reverse_lazy("api:v3:import_files-start-data-quality-checks", args=[self.import_file.pk])
        data = json.dumps({"organization_id": self.org.id})
        # the state has no custom_id_1, so it fails a default rule and is in the results
        self.state.import_file = self.import_file
        self.state.data_state = DATA_STATE_MAPPING
        self.state.save(update_fields=["import_file", "data_state"])

        self.login_as_root_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 200
        # the results are limited to the import file's access level instance
        _, results_ali_id = DataQualityCheck.get_cached_results(self.import_file.pk, self.org.id)
        assert results_ali_id == self.import_record.access_level_instance_id

        # root users can read the results by the import file ID
        results_url = reverse("api:v3:data_quality_checks-results") + f"?organization_id={self.org.id}&run_id={self.import_file.pk}"
        response = self.client.get(results_url)
        assert response.status_code == 200
        assert [result["id"] for result in response.json()["data"]] == [self.state.id]

        # child user cannot, although the import file ID can be guessed
        self.login_as_child_member()
        response = self.client.get(results_url)
        assert response.status_code == 200
        assert response.json() == {"data": None}

    def test_import_file_data_quality_results_are_limited_to_the_import_files_access_level(self):
        # a root user checks a child user's import file
        self.import_record.access_level_instance = self.child_level_instance
        self.import_record.save(update_fields=["access_level_instance"])
        self.state.import_file = self.import_file
        self.state.data_state = DATA_STATE_MAPPING
        self.state.save(update_fields=["import_file", "data_state"])

        self.login_as_root_member()
        url = reverse_lazy("api:v3:import_files-start-data-quality-checks", args=[self.import_file.pk])
        response = self.client.post(url, json.dumps({"organization_id": self.org.id}), content_type="application/json")
        assert response.status_code == 200
        # the results are limited to the import file's access level instance, not to the root user's
        _, results_ali_id = DataQualityCheck.get_cached_results(self.import_file.pk, self.org.id)
        assert results_ali_id == self.child_level_instance.id

        # so the child user can read them
        self.login_as_child_member()
        results_url = reverse("api:v3:data_quality_checks-results") + f"?organization_id={self.org.id}&run_id={self.import_file.pk}"
        response = self.client.get(results_url)
        assert response.status_code == 200
        assert [result["id"] for result in response.json()["data"]] == [self.state.id]

    def test_import_file_start_system_matching_and_geocoding(self):
        url = reverse_lazy("api:v3:import_files-start-system-matching-and-geocoding", args=[self.import_file.pk])
        data = json.dumps({"cycle_id": self.cycle.id, "organization_id": self.org.id})

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_map(self):
        url = reverse("api:v3:import_files-map", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 404

    def test_import_file_validate_use_cases(self):
        url = reverse("api:v3:import_files-validate-use-cases", args=[self.import_file.pk]) + "?organization_id=" + str(self.org.pk)

        with patch("seed.data_importer.tasks._validate_use_cases", return_value=None):
            # root users can
            self.login_as_root_member()
            response = self.client.post(url, content_type="application/json")
            assert response.status_code == 200

            # child user cannot
            self.login_as_child_member()
            response = self.client.post(url, content_type="application/json")
            assert response.status_code == 404

    def _use_test_file(self, filename):
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename
        self.import_file.file = SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes())
        self.import_file.save()

    def _get_child_property_view(self):
        child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        return PropertyView.objects.create(
            property=child_property, cycle=self.cycle, state=self.property_state_factory.get_property_state()
        )

    def test_import_file_start_save_data_cycle_must_be_in_org(self):
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_cycle = FakeCycleFactory(organization=other_org, user=self.superuser).get_cycle()
        url = reverse_lazy("api:v3:import_files-start-save-data", args=[self.import_file.pk]) + f"?organization_id={self.org.id}"

        # a cycle from another organization is rejected
        self.login_as_root_member()
        response = self.client.post(url, json.dumps({"cycle_id": other_cycle.id}), content_type="application/json")
        assert response.status_code == 400
        self.import_file.refresh_from_db()
        assert self.import_file.cycle_id is None

        # a cycle from the organization is accepted
        response = self.client.post(url, json.dumps({"cycle_id": self.cycle.id}), content_type="application/json")
        assert response.status_code == 200
        self.import_file.refresh_from_db()
        assert self.import_file.cycle_id == self.cycle.id

    def test_import_file_greenbutton_meters_preview_hierarchy(self):
        self._use_test_file("example-GreenButton-data.xml")
        url = (
            reverse("api:v3:import_files-greenbutton-meters-preview", kwargs={"pk": self.import_file.id})
            + f"?organization_id={self.org.pk}"
        )

        # child user cannot preview (and so modify) an import file above their access level, even for their own property
        self.login_as_child_member()
        response = self.client.get(url + f"&view_id={self._get_child_property_view().id}")
        assert response.status_code == 404
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {}

        # systems from other organizations are rejected
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_group = InventoryGroup.objects.create(name="other group", organization=other_org, access_level_instance=other_org.root)
        other_system = System.objects.create(name="other system", group=other_group)
        self.login_as_root_member()
        response = self.client.get(url + f"&system_id={other_system.id}")
        assert response.status_code == 400
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {}

        # systems from the organization are accepted
        group = InventoryGroup.objects.create(name="group", organization=self.org, access_level_instance=self.org.root)
        system = System.objects.create(name="system", group=group)
        response = self.client.get(url + f"&system_id={system.id}")
        assert response.status_code == 200
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {"property_id": None, "system_id": system.id}

    def test_import_file_sensors_preview_hierarchy(self):
        self._use_test_file("example-sensor-metadata.xlsx")
        url = reverse("api:v3:import_files-sensors-preview", kwargs={"pk": self.import_file.id}) + f"?organization_id={self.org.pk}"

        # child user cannot preview (and so modify) an import file above their access level, even for their own property
        self.login_as_child_member()
        response = self.client.get(url + f"&view_id={self._get_child_property_view().id}")
        assert response.status_code == 404
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {}

        # data loggers from other organizations are rejected
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_property = FakePropertyFactory(organization=other_org).get_property()
        other_data_logger = DataLogger.objects.create(property=other_property, display_name="other logger")
        self.login_as_root_member()
        response = self.client.get(url + f"&view_id={self.property_view.id}&data_logger_id={other_data_logger.id}")
        assert response.status_code == 400
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {}

        # data loggers from the organization are accepted
        data_logger = DataLogger.objects.create(property=self.property, display_name="logger")
        response = self.client.get(url + f"&view_id={self.property_view.id}&data_logger_id={data_logger.id}")
        assert response.status_code == 200
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {"data_logger_id": str(data_logger.id)}

    def test_import_file_sensor_readings_preview_data_logger_must_be_accessible(self):
        self._use_test_file("example-sensor-readings.csv")
        url = reverse("api:v3:import_files-sensor-readings-preview", kwargs={"pk": self.import_file.id}) + f"?organization_id={self.org.pk}"
        self.login_as_root_member()

        # data loggers from other organizations are rejected
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_property = FakePropertyFactory(organization=other_org).get_property()
        other_data_logger = DataLogger.objects.create(property=other_property, display_name="other logger")
        response = self.client.get(url + f"&data_logger_id={other_data_logger.id}")
        assert response.status_code == 400
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {}

        # data loggers from the organization are accepted
        data_logger = DataLogger.objects.create(property=self.property, display_name="logger")
        response = self.client.get(url + f"&data_logger_id={data_logger.id}")
        assert response.status_code == 200
        self.import_file.refresh_from_db()
        assert self.import_file.matching_results_data == {"data_logger_id": str(data_logger.id)}

    def test_import_file_pm_meters_limited_to_import_file_access_level(self):
        # self.property (root access level) has PM ID 5766973; add a child property with the file's other PM ID
        filename = "example-pm-monthly-meter-usage.xlsx"
        child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        PropertyView.objects.create(
            property=child_property, cycle=self.cycle, state=self.property_state_factory.get_property_state(pm_property_id="5766975")
        )
        child_import_record = ImportRecord.objects.create(
            owner=self.child_member_user, super_organization=self.org, access_level_instance=self.child_level_instance
        )
        child_import_file = ImportFile.objects.create(
            import_record=child_import_record,
            source_type=SEED_DATA_SOURCES[PORTFOLIO_METER_USAGE][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=(pathlib.Path(__file__).parent / "data" / filename).read_bytes()),
        )

        # a child import file only links meters to properties in its access level subtree, when previewing and saving
        self.login_as_child_member()
        url = reverse("api:v3:import_files-pm-meters-preview", args=[child_import_file.pk]) + f"?organization_id={self.org.pk}"
        response = self.client.get(url)
        assert response.status_code == 200
        assert {meter["property_id"] for meter in response.json()["proposed_imports"]} == {child_property.id}
        assert response.json()["unlinkable_pm_ids"] == [{"portfolio_manager_id": "5766973"}]

        url = reverse("api:v3:import_files-start-save-data", args=[child_import_file.pk]) + f"?organization_id={self.org.pk}"
        response = self.client.post(url, json.dumps({"cycle_id": self.cycle.id}), content_type="application/json")
        assert response.status_code == 200
        assert child_property.meters.count() == 2
        assert not self.property.meters.exists()

        # a root import file still links meters to properties at every access level
        self._use_test_file(filename)
        self.login_as_root_member()
        url = reverse("api:v3:import_files-pm-meters-preview", args=[self.import_file.pk]) + f"?organization_id={self.org.pk}"
        response = self.client.get(url)
        assert response.status_code == 200
        assert {meter["property_id"] for meter in response.json()["proposed_imports"]} == {self.property.id, child_property.id}
        assert response.json()["unlinkable_pm_ids"] == []

    def test_import_file_system_meter_upload_meter_must_be_accessible(self):
        self._use_test_file("system_meter_readings.xlsx")
        url = reverse("api:v3:import_files-system-meter-upload", args=[self.import_file.pk]) + f"?organization_id={self.org.pk}"
        self.login_as_root_member()

        # meters from other organizations are rejected
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_property = FakePropertyFactory(organization=other_org).get_property()
        other_meter = Meter.objects.create(property=other_property, type=Meter.ELECTRICITY_GRID)
        response = self.client.post(url, json.dumps({"meter_id": other_meter.id}), content_type="application/json")
        assert response.status_code == 404
        assert not MeterReading.objects.filter(meter=other_meter).exists()

        # meters from the organization are accepted
        meter = Meter.objects.create(property=self.property, type=Meter.ELECTRICITY_GRID)
        response = self.client.post(url, json.dumps({"meter_id": meter.id}), content_type="application/json")
        assert response.status_code == 200
        assert MeterReading.objects.filter(meter=meter).count() == 2

    def test_import_file_verify_data_type_mapping(self):
        url = reverse("api:v3:import_files-verify-data-type-mapping", args=[self.import_file.pk]) + f"?organization_id={self.org.pk}"

        # root users can
        self.login_as_root_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 200

        # child user cannot
        self.login_as_child_member()
        response = self.client.post(url, content_type="application/json")
        assert response.status_code == 404
