"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import gzip
import pathlib
from datetime import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from seed.landing.models import SEEDUser as User
from seed.models import BuildingFile, PropertyView, StatusLabel
from seed.test_helpers.fake import (
    FakeColumnFactory,
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakeTaxLotStateFactory,
)
from seed.tests.util import DeleteModelsTestCase
from seed.utils.organizations import create_organization


class InventoryViewTests(DeleteModelsTestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_superuser(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.status_label = StatusLabel.objects.create(name="test", super_organization=self.org)

        self.column_factory = FakeColumnFactory(organization=self.org)
        self.cycle_factory = FakeCycleFactory(organization=self.org, user=self.user)
        self.property_factory = FakePropertyFactory(organization=self.org)
        self.property_state_factory = FakePropertyStateFactory(organization=self.org)
        self.taxlot_state_factory = FakeTaxLotStateFactory(organization=self.org)

        self.cycle = self.cycle_factory.get_cycle(start=datetime(2010, 10, 10, tzinfo=timezone.get_current_timezone()))

        self.client.login(**user_details)

    def test_get_hpxml(self):
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        # go to hpxml endpoint
        params = {"organization_id": self.org.pk}
        url = reverse("api:v3:properties-hpxml", args=[pv.id])
        response = self.client.get(url, params)
        self.assertIn(f"<GrossFloorArea>{state.gross_floor_area}.0</GrossFloorArea>", response.content.decode("utf-8"))
        # the XML includes uploaded files' elements, so it is downloaded rather than shown in the browser
        self.assertEqual(response["Content-Disposition"], f'attachment; filename="hpxml_property_{pv.id}.xml"')

    def test_get_hpxml_of_unreadable_stored_file(self):
        data = pathlib.Path(__file__).parent / "data"
        for name, content, error in (
            # files stored before DOCTYPEs and gzip were rejected on upload
            ("internal_entity.xml", (data / "internal_entity.xml").read_bytes(), "XML DTD/DOCTYPE declarations are not allowed"),
            # libxml2's message varies by version
            ("audit.xml", gzip.compress((data / "audit.xml").read_bytes()), ""),
        ):
            with self.subTest(name=name):
                state = self.property_state_factory.get_property_state()
                pv = PropertyView.objects.create(property=self.property_factory.get_property(), cycle=self.cycle, state=state)
                BuildingFile.objects.create(
                    file=SimpleUploadedFile(name, content), filename=name, file_type=BuildingFile.HPXML, property_state=state
                )

                response = self.client.get(reverse("api:v3:properties-hpxml", args=[pv.id]), {"organization_id": self.org.pk})
                self.assertEqual(response.status_code, 400)
                self.assertIn(f"Could not read the stored HPXML file: {error}", response.json()["message"])
