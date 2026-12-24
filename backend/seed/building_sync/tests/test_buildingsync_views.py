"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import pathlib
import struct
import zipfile
from datetime import datetime
from io import BytesIO
from os import path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from config.settings.common import BASE_DIR
from seed.landing.models import SEEDUser as User
from seed.models import BuildingFile, ColumnMappingProfile, PropertyMeasure, PropertyView, StatusLabel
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

        self.default_bsync_profile = ColumnMappingProfile.objects.get(profile_type=ColumnMappingProfile.BUILDINGSYNC_DEFAULT)

        self.client.login(**user_details)

    def test_get_building_sync(self):
        state = self.property_state_factory.get_property_state()
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        # go to buildingsync endpoint
        params = {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id}
        url = reverse("api:v3:properties-building-sync", args=[pv.id])
        response = self.client.get(url, params)
        self.assertIn(f"<auc:FloorAreaValue>{state.gross_floor_area}.0</auc:FloorAreaValue>", response.content.decode("utf-8"))
        # the XML includes uploaded files' elements, so it is downloaded rather than shown in the browser
        self.assertEqual(response["Content-Disposition"], f'attachment; filename="buildingsync_property_{pv.id}.xml"')

    def test_get_building_sync_converts_state_name_to_code(self):
        state = self.property_state_factory.get_property_state(state="Colorado")
        prprty = self.property_factory.get_property()
        pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

        params = {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id}
        url = reverse("api:v3:properties-building-sync", args=[pv.id])
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn("<auc:State>CO</auc:State>", content)
        self.assertNotIn("Colorado", content)

    def test_get_building_sync_keeps_state_code(self):
        """Orgs that already store 2-letter codes still export a valid auc:State"""
        params = {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id}
        for value in ["CO", "co"]:
            with self.subTest(state=value):
                state = self.property_state_factory.get_property_state(state=value)
                prprty = self.property_factory.get_property()
                pv = PropertyView.objects.create(property=prprty, cycle=self.cycle, state=state)

                url = reverse("api:v3:properties-building-sync", args=[pv.id])
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 200)
                self.assertIn("<auc:State>CO</auc:State>", response.content.decode("utf-8"))

    def test_upload_and_get_building_sync(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1.xml")

        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["message"], {"warnings": []})
        self.assertEqual(result["data"]["property_view"]["state"]["year_built"], 1967)
        self.assertEqual(result["data"]["property_view"]["state"]["postal_code"], "94111")

        # now get the building sync that was just uploaded
        property_id = result["data"]["property_view"]["id"]
        url = reverse("api:v3:properties-building-sync", args=[property_id])
        response = self.client.get(url, {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id})
        self.assertIn("<auc:YearOfConstruction>1967</auc:YearOfConstruction>", response.content.decode("utf-8"))

    def test_upload_measures_specific_version(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1_v2.7.0.xml")

        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["status"], "success")

        # now get the building sync that was just uploaded
        property_state_id = result["data"]["property_view"]["state"]["id"]
        # check that the property measures associated with this upload link to
        # measures with schema_version v2.7.0
        pms = PropertyMeasure.objects.filter(property_state_id=property_state_id)
        self.assertEqual(len(pms), 1)
        self.assertEqual(pms[0].measure.schema_version, "2.7.0")
        self.assertEqual(pms[0].measure.category, "service_hot_water_systems")
        self.assertEqual(pms[0].measure.name, "install_heat_pump_shw_system")

    def test_upload_and_export_2_8_0(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1_v2.8.0.xml")

        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(url, {"file": f, "file_type": "BuildingSync"})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "success", result)

        # the export loads the 2.8.0 schema and keeps the file's version
        url = reverse("api:v3:properties-building-sync", args=[result["data"]["property_view"]["id"]])
        response = self.client.get(url, {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id})
        self.assertEqual(response.status_code, 200)
        self.assertIn('version="2.8.0"', response.content.decode("utf-8"))

    def test_upload_batch_building_sync(self):
        # import a zip file of BuildingSync xmls
        # import_record =
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_and_buildingsync_ex01_measures.zip")

        url = f"/api/v3/building_files/?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)

        self.assertEqual(result["success"], True, f"Unexpected result: {result}")
        self.assertEqual(result["message"], {"warnings": []})
        self.assertEqual(result["data"]["property_view"]["state"]["year_built"], 1967)
        self.assertEqual(result["data"]["property_view"]["state"]["postal_code"], "94111")

    def test_upload_with_measure_duplicates(self):
        # import_record =
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "buildingsync_ex01_measures_bad_names.xml")

        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["status"], "success")
        expected_message = {
            "warnings": [
                "Measure category and name is not valid other_electric_motors_and_drives:replace_with_higher_efficiency_bad_name for schema version 1.0.0",
                "Measure category and name is not valid other_hvac:install_demand_control_ventilation_bad_name for schema version 1.0.0",
                "Measure associated with scenario not found. Scenario: Replace with higher efficiency Only, Measure name: Measure22",
                "Measure associated with scenario not found. Scenario: Install demand control ventilation Only, Measure name: Measure24",
            ]
        }
        self.assertEqual(result["message"], expected_message)
        self.assertEqual(len(result["data"]["property_view"]["state"]["measures"]), 28)
        self.assertEqual(len(result["data"]["property_view"]["state"]["scenarios"]), 31)
        self.assertEqual(result["data"]["property_view"]["state"]["year_built"], 1967)
        self.assertEqual(result["data"]["property_view"]["state"]["postal_code"], "94111")

        # upload the same file again
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)

        self.assertEqual(len(result["data"]["property_view"]["state"]["measures"]), 28)
        self.assertEqual(len(result["data"]["property_view"]["state"]["scenarios"]), 31)

    def test_upload_and_get_building_sync_diff_ns(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1_different_namespace.xml")

        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"

        with open(filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )

        result = json.loads(response.content)
        self.assertEqual(response.status_code, 200, f"Expected 200 response. Message body: {result}")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["message"], {"warnings": []})
        self.assertEqual(result["data"]["property_view"]["state"]["year_built"], 1889)

        # now get the building sync that was just uploaded
        property_id = result["data"]["property_view"]["id"]
        url = reverse("api:v3:properties-building-sync", args=[property_id])
        response = self.client.get(url, {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id})
        self.assertIn("<auc:YearOfConstruction>1889</auc:YearOfConstruction>", response.content.decode("utf-8"))

    def upload(self, name, content, file_type="BuildingSync"):
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        data = {"file": SimpleUploadedFile(name, content)}
        if file_type:
            data["file_type"] = file_type
        return self.client.post(url, data)

    @staticmethod
    def archive(files, compression=zipfile.ZIP_DEFLATED):
        data = BytesIO()
        with zipfile.ZipFile(data, "w", compression) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return data.getvalue()

    def test_upload_rejects_unreadable_files(self):
        data = pathlib.Path(__file__).parent / "data"
        xxe = (data / "xxe.xml").read_bytes()
        # an archive that declares a smaller size for its file, in both headers, than the file inflates to
        forged = bytearray(self.archive({"ex_1.xml": (data / "ex_1.xml").read_bytes()}))
        struct.pack_into("<I", forged, forged.find(b"PK\x03\x04") + 22, 100)
        struct.pack_into("<I", forged, forged.find(b"PK\x01\x02") + 24, 100)
        # and one whose deflate data is corrupt, after the 30-byte local header and the file name
        corrupt = bytearray(self.archive({"ex_1.xml": (data / "ex_1.xml").read_bytes()}))
        corrupt[38:58] = b"\xff" * 20
        # and ones that zipfile can't open: a name marked as UTF-8 that isn't, and an unsupported zip version (6.4)
        bad_name = bytearray(self.archive({"ex_1.xml": "<r/>"}))
        directory = bad_name.find(b"PK\x01\x02")
        bad_name[directory + 9] |= 0x08  # the UTF-8 flag, 0x800
        bad_name[directory + 46] = 0xFF
        bad_version = bytearray(self.archive({"ex_1.xml": "<r/>"}))
        bad_version[directory + 6] = 64

        for name, content, error in (
            # libxml2's message varies by version
            ("bad.xml", b"<auc:BuildingSync>", ""),
            ("xxe.xml", xxe, "XML DTD/DOCTYPE declarations are not allowed"),
            ("xxe.zip", self.archive({"xxe.xml": xxe}), "xxe.xml: XML DTD/DOCTYPE declarations are not allowed"),
            ("readme.zip", self.archive({"readme.txt": "x"}), "The archive has no XML files"),
            ("fake.zip", b"<auc:BuildingSync/>", "File is not a zip file"),
            ("forged.zip", bytes(forged), "Bad CRC-32"),
            ("corrupt.zip", bytes(corrupt), "ex_1.xml"),
            ("bzip2.zip", self.archive({"ex_1.xml": "<r/>"}, zipfile.ZIP_BZIP2), "ex_1.xml is encrypted or compressed with an unsupported"),
            ("name.zip", bytes(bad_name), "The archive can't be read: 'utf-8' codec can't decode"),
            ("version.zip", bytes(bad_version), "The archive can't be read: zip file version 6.4"),
        ):
            with self.subTest(name=name):
                response = self.upload(name, content)
                self.assertEqual(response.status_code, 400)
                result = response.json()
                self.assertEqual(len(result["message"]["errors"]), 1, result)
                self.assertIn(error, result["message"]["errors"][0])
                self.assertEqual(result["message"]["warnings"], [])

    def test_upload_zip_without_file_type(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1_and_buildingsync_ex01_measures.zip")
        response = self.upload("files.zip", pathlib.Path(filename).read_bytes(), file_type=None)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["message"]["errors"], ["file_type must be BuildingSync or HPXML"])
        # nothing was read or stored
        self.assertFalse(BuildingFile.objects.exists())

    @override_settings(ZIP_UPLOAD_MAX_MEMBER_SIZE=1000)
    def test_upload_zip_over_the_limits(self):
        filename = path.join(path.dirname(__file__), "data", "ex_1_and_buildingsync_ex01_measures.zip")
        response = self.upload("files.zip", pathlib.Path(filename).read_bytes())
        self.assertEqual(response.status_code, 400)
        self.assertIn("is larger than", response.json()["message"]["errors"][0])
        # nothing was read or stored
        self.assertFalse(BuildingFile.objects.exists())

    def test_get_building_sync_of_unreadable_stored_file(self):
        # a file stored before DOCTYPEs were rejected on upload
        state = self.property_state_factory.get_property_state()
        pv = PropertyView.objects.create(property=self.property_factory.get_property(), cycle=self.cycle, state=state)
        xxe = path.join(path.dirname(__file__), "data", "xxe.xml")
        BuildingFile.objects.create(
            file=SimpleUploadedFile("xxe.xml", pathlib.Path(xxe).read_bytes()),
            filename="xxe.xml",
            file_type=BuildingFile.BUILDINGSYNC,
            property_state=state,
        )

        url = reverse("api:v3:properties-building-sync", args=[pv.id])
        response = self.client.get(url, {"organization_id": self.org.pk, "profile_id": self.default_bsync_profile.id})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["message"], "Could not read the stored BuildingSync file: XML DTD/DOCTYPE declarations are not allowed"
        )
