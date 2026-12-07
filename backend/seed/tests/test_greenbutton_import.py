"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import os
import pathlib
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils.timezone import (
    get_current_timezone,
    make_aware,  # make_aware is used because inconsistencies exist in creating datetime with tzinfo
)

from config.settings.common import TIME_ZONE
from seed.data_importer.models import ImportFile, ImportRecord
from seed.data_importer.tasks import _save_greenbutton_data_task
from seed.landing.models import SEEDUser as User
from seed.lib.progress_data.progress_data import ProgressData
from seed.models import GREEN_BUTTON, SEED_DATA_SOURCES, Meter, MeterReading, Property, PropertyState, PropertyView
from seed.test_helpers.fake import FakeCycleFactory, FakePropertyFactory, FakePropertyStateFactory
from seed.tests.util import DataMappingBaseTestCase
from seed.utils.organizations import create_organization


class GreenButtonImportTest(DataMappingBaseTestCase):
    def setUp(self):
        self.user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
        }
        self.user = User.objects.create_superuser(email="test_user@demo.com", **self.user_details)
        self.org, _, _ = create_organization(self.user)
        self.client.login(**self.user_details)

        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        property_details = self.property_state_factory.get_details()
        property_details["organization_id"] = self.org.id
        state_1 = PropertyState(**property_details)
        state_1.save()
        self.state_1 = PropertyState.objects.get(pk=state_1.id)

        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=get_current_timezone()))

        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_1 = self.property_factory.get_property()

        self.property_view_1 = PropertyView.objects.create(property=self.property_1, cycle=self.cycle, state=self.state_1)

        self.import_record = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )

        filename = "example-GreenButton-data.xml"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        self.import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[GREEN_BUTTON][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
            matching_results_data={"property_id": self.property_1.id},
        )

        self.tz_obj = ZoneInfo(TIME_ZONE)

    def test_green_button_import_base_case(self):
        url = reverse("api:v3:import_files-start-save-data", args=[self.import_file.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        self.client.post(url, post_params)

        refreshed_property_1 = Property.objects.get(pk=self.property_1.id)
        self.assertEqual(refreshed_property_1.meters.all().count(), 1)

        meter_1 = refreshed_property_1.meters.get(type=Meter.ELECTRICITY_GRID)
        self.assertEqual(meter_1.source, Meter.GREENBUTTON)
        self.assertEqual(meter_1.source_id, "User/6150855/UsagePoint/409483/MeterReading/1/IntervalBlock/1")
        self.assertEqual(meter_1.is_virtual, False)
        self.assertEqual(meter_1.meter_readings.all().count(), 2)

        meter_reading_10, meter_reading_11 = list(meter_1.meter_readings.order_by("start_time").all())

        self.assertEqual(meter_reading_10.start_time, make_aware(datetime(2011, 3, 5, 21, 0, 0), timezone=self.tz_obj))
        self.assertEqual(meter_reading_10.end_time, make_aware(datetime(2011, 3, 5, 21, 15, 0), timezone=self.tz_obj))
        self.assertAlmostEqual(meter_reading_10.reading, 1790 * 3.41 / 1000)
        self.assertEqual(meter_reading_10.source_unit, "Wh (Watt-hours)")
        self.assertEqual(meter_reading_10.conversion_factor, 0.00341)

        self.assertEqual(meter_reading_11.start_time, make_aware(datetime(2011, 3, 5, 21, 15, 0), timezone=self.tz_obj))
        self.assertEqual(meter_reading_11.end_time, make_aware(datetime(2011, 3, 5, 21, 30, 0), timezone=self.tz_obj))
        self.assertAlmostEqual(meter_reading_11.reading, 1791 * 3.41 / 1000)
        self.assertEqual(meter_reading_11.source_unit, "Wh (Watt-hours)")
        self.assertEqual(meter_reading_11.conversion_factor, 0.00341)

        # matching_results_data gets cleared out since the field wasn't meant for this
        refreshed_import_file = ImportFile.objects.get(pk=self.import_file.id)
        self.assertEqual(refreshed_import_file.matching_results_data, {})

        # file should be disassociated from cycle too
        self.assertEqual(refreshed_import_file.cycle_id, None)

    def test_existing_meter_is_found_and_used_if_import_file_should_reference_it(self):
        property = Property.objects.get(pk=self.property_1.id)

        # Create a meter with the same details of the meter in the import file
        unsaved_meter = Meter(
            property=property,
            source=Meter.GREENBUTTON,
            source_id="User/6150855/UsagePoint/409483/MeterReading/1/IntervalBlock/1",
            type=Meter.ELECTRICITY_GRID,
        )
        unsaved_meter.save()
        existing_meter = Meter.objects.get(pk=unsaved_meter.id)

        # Create a reading with a different date from those in the import file
        unsaved_meter_reading = MeterReading(
            meter=existing_meter,
            start_time=make_aware(datetime(2018, 1, 1, 0, 0, 0), timezone=self.tz_obj),
            end_time=make_aware(datetime(2018, 2, 1, 0, 0, 0), timezone=self.tz_obj),
            reading=12345,
            conversion_factor=1.0,
        )
        unsaved_meter_reading.save()
        existing_meter_reading = MeterReading.objects.get(reading=12345)

        url = reverse("api:v3:import_files-start-save-data", args=[self.import_file.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        self.client.post(url, post_params)

        refreshed_property_1 = Property.objects.get(pk=self.property_1.id)
        self.assertEqual(refreshed_property_1.meters.all().count(), 1)

        refreshed_meter = refreshed_property_1.meters.get(type=Meter.ELECTRICITY_GRID)

        meter_reading_10, meter_reading_11, meter_reading_12 = list(refreshed_meter.meter_readings.order_by("start_time").all())
        self.assertAlmostEqual(meter_reading_10.reading, 1790 * 3.41 / 1000)
        self.assertAlmostEqual(meter_reading_11.reading, 1791 * 3.41 / 1000)

        # Sanity check to be sure, nothing was changed with existing meter reading
        self.assertEqual(meter_reading_12, existing_meter_reading)

    def test_existing_meter_reading_has_reading_source_unit_and_conversion_factor_updated_if_import_file_references_previous_entry(self):
        property = Property.objects.get(pk=self.property_1.id)

        # Create a meter with the same details of one meter in the import file
        unsaved_meter = Meter(
            property=property,
            source=Meter.GREENBUTTON,
            source_id="User/6150855/UsagePoint/409483/MeterReading/1/IntervalBlock/1",
            type=Meter.ELECTRICITY_GRID,
        )
        unsaved_meter.save()
        existing_meter = Meter.objects.get(pk=unsaved_meter.id)

        # Create a reading with the same date as one from the import file but different reading
        start_time = make_aware(datetime(2011, 3, 5, 21, 0, 0), timezone=self.tz_obj)
        end_time = make_aware(datetime(2011, 3, 5, 21, 15, 0), timezone=self.tz_obj)

        unsaved_meter_reading = MeterReading(
            meter=existing_meter, start_time=start_time, end_time=end_time, reading=1000, source_unit="GJ", conversion_factor=947.82
        )
        unsaved_meter_reading.save()

        url = reverse("api:v3:import_files-start-save-data", args=[self.import_file.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        self.client.post(url, post_params)

        # Just as in the first test, 2 meter readings should exist
        self.assertEqual(MeterReading.objects.all().count(), 2)

        refreshed_property = Property.objects.get(pk=self.property_1.id)
        refreshed_meter = refreshed_property.meters.get(type=Meter.ELECTRICITY_GRID)
        meter_reading = refreshed_meter.meter_readings.get(start_time=start_time)

        self.assertEqual(meter_reading.end_time, end_time)
        self.assertAlmostEqual(meter_reading.reading, 1790 * 3.41 / 1000)
        self.assertEqual(meter_reading.source_unit, "Wh (Watt-hours)")
        self.assertEqual(meter_reading.conversion_factor, 0.00341)

    def test_the_response_contains_expected_and_actual_reading_counts(self):
        url = reverse("api:v3:import_files-start-save-data", args=[self.import_file.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        response = self.client.post(url, post_params)

        result = json.loads(response.content)

        expectation = [
            {
                "source_id": "409483",
                "property_id": self.property_1.id,
                "system_id": None,
                "incoming": 2,
                "type": "Electric - Grid",
                "successfully_imported": 2,
            },
        ]

        self.assertEqual(result["message"], expectation)

    def test_error_noted_in_response_if_meter_has_overlapping_readings_in_the_same_batch(self):
        filename = "example-GreenButton-data-1002-1-dup.xml"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/../data_importer/tests/data/" + filename

        one_dup_import_file = ImportFile.objects.create(
            import_record=self.import_record,
            source_type=SEED_DATA_SOURCES[GREEN_BUTTON][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
            matching_results_data={"property_id": self.property_1.id},
        )

        url = reverse("api:v3:import_files-start-save-data", args=[one_dup_import_file.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        response = self.client.post(url, post_params)
        result = json.loads(response.content)

        expectation = [
            {
                "source_id": "409483",
                "property_id": self.property_1.id,
                "system_id": None,
                "type": "Electric - Grid",
                "incoming": 1002,
                "successfully_imported": 1000,
                "errors": "Import failed. Unable to import data with duplicate start and end date pairs.",
            },
        ]

        self.assertEqual(result["message"], expectation)

    def test_import_different_ordered_file(self):
        # import a file whose format is slightly different
        filename = "example-GreenButton-data2.xml"
        filepath = os.path.dirname(os.path.abspath(__file__)) + "/data/" + filename

        self.property_state_factory2 = FakePropertyStateFactory(organization=self.org)
        property_details2 = self.property_state_factory2.get_details()
        property_details2["organization_id"] = self.org.id
        state_2 = PropertyState(**property_details2)
        state_2.save()
        self.state_2 = PropertyState.objects.get(pk=state_2.id)

        self.property_factory2 = FakePropertyFactory(organization=self.org)
        self.property_2 = self.property_factory2.get_property()

        self.property_view_2 = PropertyView.objects.create(property=self.property_2, cycle=self.cycle, state=self.state_2)

        self.import_record2 = ImportRecord.objects.create(
            owner=self.user, last_modified_by=self.user, super_organization=self.org, access_level_instance=self.org.root
        )

        self.import_file2 = ImportFile.objects.create(
            import_record=self.import_record2,
            source_type=SEED_DATA_SOURCES[GREEN_BUTTON][1],
            uploaded_filename=filename,
            file=SimpleUploadedFile(name=filename, content=pathlib.Path(filepath).read_bytes()),
            cycle=self.cycle,
            matching_results_data={"property_id": self.property_2.id},
        )

        url = reverse("api:v3:import_files-start-save-data", args=[self.import_file2.id])
        url += f"?organization_id={self.org.pk}"
        post_params = {"cycle_id": self.cycle.pk}
        self.client.post(url, post_params)

        refreshed_property_2 = Property.objects.get(pk=self.property_2.id)
        self.assertEqual(refreshed_property_2.meters.all().count(), 1)

        meter_2 = refreshed_property_2.meters.get(type=Meter.ELECTRICITY_GRID)
        self.assertEqual(meter_2.source, Meter.GREENBUTTON)
        self.assertEqual(meter_2.source_id, "User/456/UsagePoint/123/MeterReading/01/IntervalBlock/789")
        self.assertEqual(meter_2.is_virtual, False)
        self.assertEqual(meter_2.meter_readings.all().count(), 22)

    def test_save_greenbutton_data_task_binds_source_unit(self):
        # From the reporter's PR (SEED-platform/seed#5434): the readings' units are stored as data, never run as SQL
        meter = Meter.objects.create(property_id=self.property_1.id, source_id="pt", type=Meter.ELECTRICITY_GRID)
        payload = "kBtu'||(SELECT pg_sleep(10))||'"
        readings = [
            {
                "start_time": datetime(2020, 1, 1, 0, 0, tzinfo=UTC),
                "end_time": datetime(2020, 1, 1, 1, 0, tzinfo=UTC),
                "reading": 1.0,
                "source_unit": payload,
                "conversion_factor": 1.0,
            }
        ]
        progress_data = ProgressData("save-greenbutton-sqli-test", self.id())
        progress_data.total = 1
        progress_data.save()

        _save_greenbutton_data_task(readings, meter.id, "upid", progress_data.key)

        self.assertEqual(MeterReading.objects.get(meter=meter).source_unit, payload)
