"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from datetime import UTC, datetime

from django.test import TestCase

from seed.data_importer.tasks import _save_greenbutton_data_task
from seed.landing.models import SEEDUser as User
from seed.lib.progress_data.progress_data import ProgressData
from seed.models.meters import Meter, MeterReading
from seed.test_helpers.fake import FakePropertyFactory
from seed.utils.organizations import create_organization


class SaveMeterReadingsTests(TestCase):
    def setUp(self):
        user = User.objects.create_superuser(username="t@demo.com", password="p", email="t@demo.com")
        self.org, _, _ = create_organization(user)
        self.property = FakePropertyFactory(organization=self.org).get_property()

    def test_save_greenbutton_data_task_binds_source_unit(self):
        meter = Meter.objects.create(property_id=self.property.id, source_id="pt", type=Meter.ELECTRICITY_GRID)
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

        stored = MeterReading.objects.get(meter=meter)
        self.assertEqual(stored.source_unit, payload)
