"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import os
import tempfile
from os import path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from config.settings.common import BASE_DIR
from seed.models import Measure, Property, PropertyMeasure, User
from seed.models.building_file import BuildingFile
from seed.models.events import ATEvent
from seed.models.meters import Meter, MeterReading
from seed.models.scenarios import Scenario
from seed.test_helpers.fake import FakeCycleFactory, FakePropertyViewFactory
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


class TestBuildingFiles(TestCase):
    def setUp(self):
        user_details = {"username": "test_user@demo.com", "password": "test_pass", "email": "test_user@demo.com"}
        self.user = User.objects.create_superuser(**user_details)
        self.org, _, _ = create_organization(self.user)

    def test_file_type_lookup(self):
        self.assertEqual(BuildingFile.str_to_file_type(None), None)
        self.assertEqual(BuildingFile.str_to_file_type(""), None)
        self.assertEqual(BuildingFile.str_to_file_type(1), 1)
        self.assertEqual(BuildingFile.str_to_file_type("1"), 1)
        self.assertEqual(BuildingFile.str_to_file_type("BuildingSync"), 1)
        self.assertEqual(BuildingFile.str_to_file_type("BUILDINGSYNC"), 1)
        self.assertEqual(BuildingFile.str_to_file_type("Unknown"), 0)
        self.assertEqual(BuildingFile.str_to_file_type("hpxml"), 3)

    def test_file_type_lookup_rejects_unknown_types(self):
        self.assertEqual(BuildingFile.str_to_file_type(0), 0)
        self.assertEqual(BuildingFile.str_to_file_type("0"), 0)
        self.assertEqual(BuildingFile.str_to_file_type(3), 3)
        for file_type in ("2", "99", "-1", 2, "html", "1.5", [1]):
            with self.subTest(file_type=file_type):
                self.assertIsNone(BuildingFile.str_to_file_type(file_type))

    def test_buildingsync_constructor(self):
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1.xml")
        with open(filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(property_state.address_line_1, "123 Main St")
        self.assertEqual(property_state.property_type, "Office")
        self.assertEqual(messages, {"errors": [], "warnings": []})

    def test_buildingsync_constructor_diff_ns(self):
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_different_namespace.xml")
        with open(filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(property_state.address_line_1, "1215 - 18th St")
        self.assertEqual(messages, {"errors": [], "warnings": []})

    def test_buildingsync_constructor_single_scenario(self):
        # test having only 1 measure and 1 scenario
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "test_single_scenario.xml")
        with open(filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(property_state.address_line_1, "123 Main St")
        self.assertEqual(messages, {"errors": [], "warnings": []})

        events = ATEvent.objects.filter(property=property_view.property)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.property_id, property_view.property_id)
        self.assertEqual(event.cycle_id, property_view.cycle_id)
        self.assertEqual(event.building_file_id, bf.id)
        self.assertEqual(len(event.scenarios.all()), 1)

    def _process_new_measure_names(self, version):
        """Import the fixture using the four measure names added in 2.8.0, declared as the given version"""
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_v2.8.0.xml")
        with open(filename, "rb") as f:
            content = f.read().replace(b"2.8.0", version.encode())

        bf = BuildingFile.objects.create(
            file=SimpleUploadedFile(f"ex_1_v{version}.xml", content),
            filename=f"ex_1_v{version}.xml",
            file_type=BuildingFile.BUILDINGSYNC,
        )
        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status, messages)
        self.assertEqual(messages["errors"], [])
        return PropertyMeasure.objects.filter(property_state=property_state), messages["warnings"]

    def test_buildingsync_2_8_0_saves_new_measures_with_costs(self):
        property_measures, warnings = self._process_new_measure_names("2.8.0")

        self.assertEqual(warnings, [])
        self.assertEqual(
            list(
                property_measures.order_by("description").values_list(
                    "measure__category",
                    "measure__name",
                    "measure__schema_version",
                    "cost_total_first",
                    "cost_installation",
                    "cost_material",
                )
            ),
            [
                ("building_automation_systems", "increase_cooling_setpoints", "2.8.0", 1000, 300, 700),
                ("building_automation_systems", "decrease_heating_setpoints", "2.8.0", 1010, 301, 709),
                ("building_envelope_modifications", "increase_window_insulation", "2.8.0", 1020, 302, 718),
                ("chilled_water_hot_water_and_steam_distribution_systems", "optimize_hydronic_heating", "2.8.0", 1030, 303, 727),
            ],
        )

    def test_buildingsync_older_files_do_not_use_newer_measures(self):
        for version in ["2.6.0", "2.7.0"]:
            with self.subTest(version=version):
                property_measures, warnings = self._process_new_measure_names(version)

                self.assertEqual(property_measures.count(), 0)
                self.assertEqual(len([w for w in warnings if w.startswith("Measure category and name is not valid")]), 4)

    def test_buildingsync_measures_fall_back_to_latest_schema_version(self):
        # A 2.6.0 file falls back to 2.7.0: the org has no 2.6.0 measures, and 2.8.0 must not change older imports
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_v2.7.0.xml")
        with open(filename, "rb") as f:
            content = f.read().replace(b"v2.7.0", b"v2.6.0").replace(b'version="2.7.0"', b'version="2.6.0"')
        self.assertFalse(Measure.objects.filter(organization=self.org, schema_version="2.6.0").exists())

        bf = BuildingFile.objects.create(
            file=SimpleUploadedFile("ex_1_v2.6.0.xml", content),
            filename="ex_1_v2.6.0.xml",
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(messages["errors"], [])
        self.assertIn(
            "Measure service_hot_water_systems:install_heat_pump_shw_system not found for schema version 2.6.0; using schema version 2.7.0",
            messages["warnings"],
        )

        property_measures = PropertyMeasure.objects.filter(property_state=property_state)
        self.assertEqual(property_measures.count(), 1)
        self.assertEqual(property_measures.first().measure.schema_version, "2.7.0")

    def test_buildingsync_measure_annual_cost_savings(self):
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_v2.7.0.xml")
        with open(filename, "rb") as f:
            content = f.read().replace(
                b"<auc:LongDescription>Install heat pump SHW system</auc:LongDescription>",
                b"<auc:LongDescription>Install heat pump SHW system</auc:LongDescription>"
                b"<auc:MeasureSavingsAnalysis><auc:AnnualSavingsCost>1000</auc:AnnualSavingsCost></auc:MeasureSavingsAnalysis>",
            )

        bf = BuildingFile.objects.create(
            file=SimpleUploadedFile("ex_1_v2.7.0.xml", content),
            filename="ex_1_v2.7.0.xml",
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(messages["errors"], [])
        self.assertEqual(PropertyMeasure.objects.get(property_state=property_state).annual_cost_savings, 1000.0)

    def test_buildingsync_measure_and_scenario_energy_savings(self):
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "ex_1_v2.7.0.xml")
        with open(filename, "rb") as f:
            content = f.read().replace(
                b"<auc:LongDescription>Install heat pump SHW system</auc:LongDescription>",
                b"<auc:LongDescription>Install heat pump SHW system</auc:LongDescription>"
                b"<auc:MeasureSavingsAnalysis>"
                b"<auc:AnnualSavingsByFuels>"
                b"<auc:AnnualSavingsByFuel><auc:EnergyResource>Electricity</auc:EnergyResource>"
                b"<auc:AnnualSavingsNativeUnits>10</auc:AnnualSavingsNativeUnits>"
                b"<auc:ResourceUnits>kWh</auc:ResourceUnits>"
                b"</auc:AnnualSavingsByFuel>"
                b"<auc:AnnualSavingsByFuel><auc:EnergyResource>Natural gas</auc:EnergyResource>"
                b"<auc:AnnualSavingsNativeUnits>2</auc:AnnualSavingsNativeUnits>"
                b"<auc:ResourceUnits>therms</auc:ResourceUnits>"
                b"</auc:AnnualSavingsByFuel>"
                b"</auc:AnnualSavingsByFuels>"
                b"<auc:AnnualPeakElectricityReduction>7.5</auc:AnnualPeakElectricityReduction>"
                b"</auc:MeasureSavingsAnalysis>",
            )

        content = content.replace(
            b"</auc:Facility>",
            b"<auc:Reports><auc:Report><auc:Scenarios>"
            b'<auc:Scenario ID="Scenario-1"><auc:ScenarioName>Energy savings</auc:ScenarioName><auc:ScenarioType>'
            b"<auc:PackageOfMeasures><auc:AnnualSavingsByFuels>"
            b"<auc:AnnualSavingsByFuel><auc:EnergyResource>Electricity</auc:EnergyResource>"
            b"<auc:AnnualSavingsNativeUnits>5</auc:AnnualSavingsNativeUnits>"
            b"<auc:ResourceUnits>kWh</auc:ResourceUnits>"
            b"</auc:AnnualSavingsByFuel>"
            b"<auc:AnnualSavingsByFuel><auc:EnergyResource>Natural gas</auc:EnergyResource>"
            b"<auc:AnnualSavingsNativeUnits>1.25</auc:AnnualSavingsNativeUnits>"
            b"<auc:ResourceUnits>therms</auc:ResourceUnits>"
            b"</auc:AnnualSavingsByFuel>"
            b"</auc:AnnualSavingsByFuels>"
            b"<auc:AnnualPeakElectricityReduction>4.5</auc:AnnualPeakElectricityReduction>"
            b"</auc:PackageOfMeasures></auc:ScenarioType></auc:Scenario>"
            b"</auc:Scenarios></auc:Report></auc:Reports></auc:Facility>",
            1,
        )

        bf = BuildingFile.objects.create(
            file=SimpleUploadedFile("ex_1_v2.7.0.xml", content),
            filename="ex_1_v2.7.0.xml",
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(messages["errors"], [])

        measure = PropertyMeasure.objects.get(property_state=property_state)
        self.assertEqual(measure.annual_electricity_savings, 34.1)
        self.assertEqual(measure.annual_natural_gas_savings, 200.0)
        self.assertEqual(measure.annual_peak_electricity_reduction, 7.5)

        scenario = Scenario.objects.get(property_state=property_state, name="Energy savings")
        self.assertEqual(scenario.annual_electricity_savings, 17.05)
        self.assertEqual(scenario.annual_natural_gas_savings, 125.0)
        self.assertEqual(scenario.annual_peak_electricity_reduction, 4.5)

    def test_buildingsync_bricr_import(self):
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "buildingsync_v2_0_bricr_workflow.xml")
        with open(filename, "rb") as file:
            simple_uploaded_file = SimpleUploadedFile(file.name, file.read())

        bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status, f"Expected process() to succeed; messages: {messages}")
        self.assertEqual(property_state.address_line_1, "123 MAIN BLVD")
        self.assertEqual(messages, {"errors": [], "warnings": []})

        # look for scenarios, meters, and meterreadings
        scenarios = Scenario.objects.filter(property_state_id=property_state.id)
        self.assertTrue(len(scenarios) > 0)
        meters = Meter.objects.filter(scenario_id=scenarios[0].id)
        self.assertTrue(len(meters) > 0)
        readings = MeterReading.objects.filter(meter_id=meters[0].id)
        self.assertTrue(len(readings) > 0)

    def test_buildingsync_bricr_update_retains_scenarios(self):
        # -- Setup
        filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "buildingsync_v2_0_bricr_workflow.xml")
        with open(filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        status, property_state, property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status, f"Expected process() to succeed; messages: {messages}")
        self.assertEqual(property_state.address_line_1, "123 MAIN BLVD")
        self.assertEqual(messages, {"errors": [], "warnings": []})

        # look for scenarios, meters, and meterreadings
        scenarios = Scenario.objects.filter(property_state_id=property_state.id)
        self.assertTrue(len(scenarios) > 0)
        meters = Meter.objects.filter(scenario_id=scenarios[0].id)
        self.assertTrue(len(meters) > 0)
        readings = MeterReading.objects.filter(meter_id=meters[0].id)
        self.assertTrue(len(readings) > 0)

        # -- Act
        new_bf = BuildingFile.objects.create(
            file=simple_uploaded_file,
            filename=filename,
            file_type=BuildingFile.BUILDINGSYNC,
        )

        # UPDATE the property using the same file
        status, new_property_state, property_view, messages = new_bf.process(self.org.id, self.org.cycles.first(), property_view)

        # -- Assert
        self.assertTrue(status, f"Expected process() to succeed; messages: {messages}")
        self.assertEqual(new_property_state.address_line_1, "123 MAIN BLVD")
        self.assertEqual(messages, {"errors": [], "warnings": []})

        # look for scenarios, meters, and meterreadings
        self.assertNotEqual(property_state.id, new_property_state.id, "Expected BuildingFile to create a new property state")
        scenarios = Scenario.objects.filter(property_state_id=new_property_state.id)
        self.assertTrue(len(scenarios) > 0)
        meters = Meter.objects.filter(scenario_id=scenarios[0].id)
        self.assertTrue(len(meters) > 0)
        readings = MeterReading.objects.filter(meter_id=meters[0].id)
        self.assertTrue(len(readings) > 0)

    def test_hpxml_constructor(self):
        filename = path.join(BASE_DIR, "seed", "hpxml", "tests", "data", "audit.xml")
        with open(filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        bf = BuildingFile.objects.create(file=simple_uploaded_file, filename=filename, file_type=BuildingFile.HPXML)

        status, property_state, _property_view, messages = bf.process(
            self.org.id, self.org.cycles.first(), access_level_instance=self.org.root
        )
        self.assertTrue(status)
        self.assertEqual(property_state.owner, "Jane Customer")
        self.assertEqual(property_state.energy_score, 8)
        self.assertEqual(messages, {"errors": [], "warnings": []})


class TestBuildingFilesPermission(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = self.cycle_factory.get_cycle()

        self.root_property = self.property_factory.get_property(access_level_instance=self.root_level_instance)
        self.root_property_state = self.property_state_factory.get_property_state()
        self.root_property_view = self.property_view_factory.get_property_view(prprty=self.root_property, state=self.root_property_state)

        self.child_property = self.property_factory.get_property(access_level_instance=self.child_level_instance)
        self.child_property_state = self.property_state_factory.get_property_state()
        self.child_property_view = self.property_view_factory.get_property_view(prprty=self.child_property, state=self.child_property_state)

        self.filename = path.join(BASE_DIR, "seed", "building_sync", "tests", "data", "buildingsync_v2_0_bricr_workflow.xml")
        with open(self.filename, "rb") as f:
            simple_uploaded_file = SimpleUploadedFile(f.name, f.read())

        self.root_bf = BuildingFile.objects.create(
            file=simple_uploaded_file, filename=self.filename, file_type=BuildingFile.BUILDINGSYNC, property_state=self.root_property_state
        )

        self.child_bf = BuildingFile.objects.create(
            file=simple_uploaded_file, filename=self.filename, file_type=BuildingFile.BUILDINGSYNC, property_state=self.child_property_state
        )

    def test_list_and_get_files_of_a_state_shared_by_views_in_several_cycles(self):
        # a second view of the root property, in another cycle, sharing the state that has the building file
        self.property_view_factory.get_property_view(prprty=self.root_property, cycle=self.cycle, state=self.root_property_state)

        self.login_as_root_member()
        result = self.client.get(reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}")
        # each file is listed once
        assert sorted(d["id"] for d in result.json()["data"]) == sorted([self.root_bf.id, self.child_bf.id])
        url = reverse("api:v3:building_files-detail", args=[self.root_bf.id]) + f"?organization_id={self.org.id}"
        assert self.client.get(url).status_code == 200

    def test_list(self):
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}"

        self.login_as_root_member()
        result = self.client.get(url)
        assert {d["id"] for d in result.json()["data"]} == {self.root_bf.id, self.child_bf.id}

        self.login_as_child_member()
        result = self.client.get(url)
        assert {d["id"] for d in result.json()["data"]} == {self.child_bf.id}

    def test_get(self):
        url = reverse("api:v3:building_files-detail", args=[self.root_bf.id]) + f"?organization_id={self.org.id}"

        self.login_as_root_member()
        result = self.client.get(url)
        assert result.status_code == 200

        self.login_as_child_member()
        result = self.client.get(url)
        assert result.status_code == 404

    def test_create(self):
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"

        self.login_as_root_member()
        with open(self.filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )
        property = Property.objects.get(pk=response.json()["data"]["property_view"]["property"])
        assert property.access_level_instance == self.root_level_instance

        self.login_as_child_member()
        with open(self.filename, "rb") as f:
            response = self.client.post(
                url,
                {
                    "file": f,
                    "file_type": "BuildingSync",
                },
            )
        property = Property.objects.get(pk=response.json()["data"]["property_view"]["property"])
        assert property.access_level_instance == self.child_level_instance

    def test_list_and_get_exclude_other_organizations(self):
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_view = FakePropertyViewFactory(organization=other_org).get_property_view()
        with open(self.filename, "rb") as f:
            other_bf = BuildingFile.objects.create(
                file=SimpleUploadedFile(f.name, f.read()),
                filename=self.filename,
                file_type=BuildingFile.BUILDINGSYNC,
                property_state=other_view.state,
            )

        self.login_as_root_member()
        result = self.client.get(reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}")
        assert {d["id"] for d in result.json()["data"]} == {self.root_bf.id, self.child_bf.id}

        url = reverse("api:v3:building_files-detail", args=[other_bf.id]) + f"?organization_id={self.org.id}"
        result = self.client.get(url)
        assert result.status_code == 404

    def test_create_in_other_organization_cycle(self):
        other_org, _, _ = create_organization(self.superuser, "other-organization")
        other_cycle = FakeCycleFactory(organization=other_org, user=self.superuser).get_cycle()
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}&cycle_id={other_cycle.id}"

        self.login_as_root_member()
        with open(self.filename, "rb") as f:
            response = self.client.post(url, {"file": f, "file_type": "BuildingSync"})
        assert response.status_code == 400
        assert response.json() == {"success": False, "message": "Cycle does not exist"}
        assert not other_cycle.propertyview_set.exists()

    def test_create_rejects_bad_file_type_or_cycle_before_storing_the_file(self):
        url = reverse("api:v3:building_files-list") + f"?organization_id={self.org.id}"
        files_before = BuildingFile.objects.count()
        self.login_as_root_member()

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            for file_type in (None, "", "Unknown", "0", "2", "99", "html"):
                with self.subTest(file_type=file_type), open(self.filename, "rb") as f:
                    data = {"file": f} if file_type is None else {"file": f, "file_type": file_type}
                    response = self.client.post(url + f"&cycle_id={self.cycle.id}", data)
                    assert response.status_code == 400
                    assert response.json()["message"] == {"errors": ["file_type must be BuildingSync or HPXML"], "warnings": []}

            with open(self.filename, "rb") as f:
                response = self.client.post(url + "&cycle_id=abc", {"file": f, "file_type": "BuildingSync"})
            assert response.status_code == 400
            assert response.json() == {"success": False, "message": "Cycle ID must be an integer"}

            # nothing was stored
            assert BuildingFile.objects.count() == files_before
            assert not any(files for _, _, files in os.walk(media_root))
