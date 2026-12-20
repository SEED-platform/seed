"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Offering only the questions an inventory has the data to answer: the starter questions, and what the follow-ups may be about
"""

from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from seed.agent import coverage
from seed.agent.columns import property_columns
from seed.agent.coverage import Insight
from seed.models import Meter, MeterReading, PropertyState, PropertyView, StatusLabel, User
from seed.test_helpers.fake import FakeElementFactory
from seed.tests.test_agent import monthly
from seed.tests.test_agent_reports import ReportBuildingsTestCase

EVERYTHING = frozenset(
    {
        "meters",
        "access_levels",
        "equipment:boilers",
        "label:compliant",
        "column:site_eui",
        "column:source_eui",
        "column:gross_floor_area",
        "column:property_type",
        "benchmark",
    }
)


class ThresholdTests(SimpleTestCase):
    def test_a_measure_compared_across_buildings_needs_a_few_buildings_and_a_tenth_of_them(self):
        cases = {(0, 0): False, (2, 100): False, (9, 100): False, (10, 100): True, (1, 1): True, (2, 3): False, (3, 3): True}
        for (count, total), wanted in cases.items():
            with self.subTest(count=count, total=total):
                self.assertEqual(coverage.enough(count, total), wanted)

    def test_something_to_find_needs_only_a_few_buildings_whatever_their_share(self):
        cases = {(0, 5): False, (2, 100): False, (3, 1000): True, (1, 1): True, (2, 2): True, (1, 2): False}
        for (count, total), wanted in cases.items():
            with self.subTest(count=count, total=total):
                self.assertEqual(coverage.present(count, total), wanted)


class StarterTests(SimpleTestCase):
    def test_a_starter_is_offered_only_when_every_need_of_it_is_met(self):
        everything = coverage.starters(Insight(100, EVERYTHING, ("boilers",)))
        self.assertEqual(len(everything), len(coverage.STARTERS))

        without_meters = coverage.starters(Insight(100, EVERYTHING - {"meters"}, ("boilers",)))
        self.assertNotIn("Which buildings have large summer energy use?", without_meters)
        self.assertEqual(len(without_meters), len(everything) - 1)

        without_boilers = coverage.starters(Insight(100, EVERYTHING - {"equipment:boilers"}))
        self.assertNotIn("Which buildings have boilers?", without_boilers)
        self.assertEqual(len(without_boilers), len(everything) - 1)

        without_levels = coverage.starters(Insight(100, EVERYTHING - {"access_levels"}, ("boilers",)))
        self.assertEqual(len(without_levels), len(everything) - 2)  # the breakdown and the inconsistencies

    def test_nothing_is_offered_for_data_that_is_not_there(self):
        self.assertEqual(coverage.starters(Insight()), [])

    def test_the_questions_that_need_one_column_go_when_that_column_does(self):
        questions = coverage.starters(Insight(100, EVERYTHING - {"column:source_eui", "column:gross_floor_area"}))
        self.assertNotIn("Which buildings have source EUI > 150?", questions)
        self.assertNotIn("Which buildings are larger than 1,000,000 sqft?", questions)
        self.assertNotIn("Which buildings are labeled Compliant and larger than 100,000 sqft?", questions)
        self.assertIn("Which buildings have EUI > 100?", questions)


class InsightTestCase(ReportBuildingsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.views = {view.state.property_name: view for view in PropertyView.objects.filter(property__organization=self.org)}

    def insight(self, ali=None) -> Insight:
        return coverage.insight_of(self.org, ali or self.org.root, self.cycle, property_columns(self.org.id))

    def add_year_of_readings(self, *names):
        for name in names:
            meter = Meter.objects.create(property=self.views[name].property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)
            for start, end, kbtu in monthly(2023, dict.fromkeys(range(1, 13), 1000)):
                MeterReading.objects.create(meter=meter, start_time=start, end_time=end, reading=kbtu, conversion_factor=1)

    def add_boilers(self, *names):
        for name in names:
            FakeElementFactory(organization=self.org).get_element(property=self.views[name].property, description="Gas boiler")


class InsightTests(InsightTestCase):
    def test_the_levels_and_the_columns_that_buildings_have_values_of_are_found(self):
        insight = self.insight()

        self.assertEqual(insight.total, 12)
        self.assertTrue(insight.has("access_levels", "column:property_type", "column:gross_floor_area"))
        self.assertFalse(insight.metered)
        self.assertEqual(insight.equipment, ())

    def test_a_column_that_only_a_few_buildings_have_a_value_of_is_not_found(self):
        PropertyState.objects.filter(organization=self.org).update(source_eui=120)
        self.assertTrue(self.insight().has("column:source_eui"))

        PropertyState.objects.filter(organization=self.org).exclude(
            pk__in=[view.state_id for view in list(self.views.values())[:2]]
        ).update(source_eui=None)
        self.assertFalse(self.insight().has("column:source_eui"))

    def test_an_organization_without_access_levels_cannot_be_asked_for_reports(self):
        self.org.access_level_names = ["root"]
        self.org.save()
        self.assertFalse(self.insight().reports)

    def test_enough_buildings_need_a_year_of_readings_for_energy_use_to_be_found(self):
        self.add_year_of_readings("A1", "A2")
        self.assertFalse(self.insight().metered, "two of twelve buildings")

        cache.clear()
        self.add_year_of_readings("A3")
        self.assertTrue(self.insight().metered)

    def test_a_few_months_of_readings_are_not_a_year(self):
        for name in ("A1", "A2", "A3"):
            meter = Meter.objects.create(property=self.views[name].property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)
            for start, end, kbtu in monthly(2023, {6: 1000, 7: 1000}):
                MeterReading.objects.create(meter=meter, start_time=start, end_time=end, reading=kbtu, conversion_factor=1)

        self.assertFalse(self.insight().metered)

    def test_equipment_is_found_when_a_few_buildings_have_records_that_mention_it(self):
        self.add_boilers("A1", "A2")
        self.assertEqual(self.insight().equipment, ())

        cache.clear()
        self.add_boilers("A3")
        insight = self.insight()
        self.assertEqual(insight.equipment, ("boilers",))
        self.assertTrue(insight.has("equipment:boilers"))
        self.assertFalse(insight.has("equipment:chillers"))

    def test_a_label_is_found_when_a_few_buildings_have_it(self):
        label = StatusLabel.objects.get(super_organization=self.org, name="Compliant")
        for name in ("A1", "A2"):
            self.views[name].labels.add(label)
        self.assertFalse(self.insight().has("label:compliant"))

        self.views["A3"].labels.add(label)
        self.assertTrue(self.insight().has("label:compliant"))

    def test_only_the_buildings_a_user_may_see_are_counted(self):
        self.add_boilers("N1", "N2", "G1")  # all under North, which the child level cannot see
        self.assertEqual(self.insight().equipment, ("boilers",))
        self.assertEqual(self.insight(self.child).equipment, ())
        self.assertEqual(self.insight(self.child).total, 6)

    def test_what_takes_long_to_find_is_kept_for_a_while(self):
        self.add_boilers("A1", "A2", "A3")
        self.assertEqual(self.insight().equipment, ("boilers",))

        self.add_boilers("B1")
        with mock.patch("seed.agent.coverage.measured") as measured:
            self.assertEqual(self.insight().equipment, ("boilers",))
        measured.assert_not_called()

        cache.clear()
        self.assertEqual(self.insight().equipment, ("boilers",))


class ExamplesEndpointTests(InsightTestCase):
    def get(self, cycle_id=None, org_id=None):
        url = reverse("api:v4:agent-inventory-examples")
        query = f"?organization_id={org_id or self.org.id}&cycle_id={self.cycle.id if cycle_id is None else cycle_id}"
        with override_settings(SEED_AGENT_ENABLED=True):
            return self.client.get(url + query)

    def test_a_user_is_offered_the_questions_their_buildings_have_the_data_for(self):
        self.login_as_root_owner()
        questions = self.get().json()["questions"]

        self.assertIn("Give me a breakdown of property types at each access level", questions)
        self.assertNotIn("Which buildings have large summer energy use?", questions)
        self.assertNotIn("Which buildings have boilers?", questions)

        cache.clear()
        self.add_year_of_readings("A1", "A2", "A3")
        self.add_boilers("A1", "A2", "A3")
        questions = self.get().json()["questions"]
        self.assertIn("Which buildings have large summer energy use?", questions)
        self.assertIn("Which buildings have boilers?", questions)

    def test_a_user_of_a_lower_access_level_is_offered_what_only_their_buildings_have(self):
        self.add_boilers("N1", "N2", "G1")
        self.login_as_root_owner()
        self.assertIn("Which buildings have boilers?", self.get().json()["questions"])

        self.login_as_child_member()
        self.assertNotIn("Which buildings have boilers?", self.get().json()["questions"])

    def test_the_endpoint_refuses_what_it_cannot_use(self):
        self.login_as_root_owner()
        self.assertEqual(self.get(cycle_id=0).status_code, 404)
        self.assertEqual(self.get(cycle_id="x").status_code, 404)

    def test_a_user_of_another_organization_is_refused(self):
        outsider = {"username": "outsider@demo.com", "email": "outsider@demo.com", "password": "test_pass"}
        User.objects.create_user(**outsider)
        self.client.logout()
        self.client.login(username=outsider["username"], password=outsider["password"])
        self.assertEqual(self.get().status_code, 403)

    def test_the_endpoint_is_off_with_the_agent(self):
        self.login_as_root_owner()
        url = reverse("api:v4:agent-inventory-examples") + f"?organization_id={self.org.id}&cycle_id={self.cycle.id}"
        with override_settings(SEED_AGENT_ENABLED=False):
            self.assertEqual(self.client.get(url).status_code, 404)
