"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from itertools import pairwise

from django.core.management import call_command
from django.test import TestCase

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization
from seed.management.commands.create_and_load_sample_data import update_property_views, update_taxlot_views
from seed.models import Column, Cycle, PropertyAuditLog, PropertyView, TaxLotAuditLog, TaxLotView
from seed.models.auditlog import AUDIT_IMPORT, AUDIT_USER_EDIT


class TestCreateAndLoadSampleData(TestCase):
    def _run(self, years, audit_depth=1):
        call_command(
            "create_and_load_sample_data",
            "--A=2",
            "--B=1",
            "--C=1",
            "--D=1",
            f"--Y={years}",
            f"--audit-depth={audit_depth}",
            verbosity=0,
        )
        return Organization.objects.get(name="SampleDataDemo_caseALL")

    def test_single_year(self):
        org = self._run("2022")

        self.assertTrue(Column.objects.filter(organization=org).exists())
        self.assertTrue(Cycle.objects.filter(organization=org, name="2022 Annual").exists())
        self.assertGreater(PropertyView.objects.filter(cycle__organization=org).count(), 0)
        self.assertGreater(TaxLotView.objects.filter(cycle__organization=org).count(), 0)

    def test_multiple_years_with_audit_history(self):
        org = self._run("2022,2023", audit_depth=2)

        self.assertEqual(Cycle.objects.filter(organization=org, name__in=["2022 Annual", "2023 Annual"]).count(), 2)
        property_views = PropertyView.objects.filter(cycle__organization=org)
        taxlot_views = TaxLotView.objects.filter(cycle__organization=org)
        self.assertGreater(property_views.count(), 0)
        self.assertGreater(taxlot_views.count(), 0)

        for views, log_model in ((property_views, PropertyAuditLog), (taxlot_views, TaxLotAuditLog)):
            for view in views:
                self.assertEqual(view.state.organization_id, org.id)
                logs = list(log_model.objects.filter(view=view).order_by("pk"))
                # creation log followed by one edit per audit-depth update
                self.assertEqual(len(logs), 3, view)
                self.assertEqual(logs[0].record_type, AUDIT_IMPORT)
                self.assertIsNone(logs[0].parent1)
                for parent, log in pairwise(logs):
                    self.assertEqual(log.record_type, AUDIT_USER_EDIT)
                    self.assertEqual(log.parent1_id, parent.pk)
                    self.assertEqual(log.parent_state1_id, parent.state_id)
                self.assertEqual(logs[-1].state_id, view.state_id)

    def test_earlier_cycle_keeps_its_own_state(self):
        org = self._run("2022,2023")

        early = TaxLotView.objects.filter(cycle__organization=org, cycle__name="2022 Annual")
        late = TaxLotView.objects.filter(cycle__organization=org, cycle__name="2023 Annual")
        self.assertGreater(early.count(), 0)
        self.assertFalse({v.state_id for v in early} & {v.state_id for v in late})
        for view in late:
            self.assertEqual(view.state.extra_data["Tax Year"], "2023")
        for view in early:
            self.assertNotEqual(view.state.extra_data["Tax Year"], "2023")

    def _assert_records_carried_across_cycles(self, audit_depth):
        org = self._run("2022,2023", audit_depth=audit_depth)

        # A: 2 properties and 2 taxlots, B: 3 and 1, C: 1 and 3, D: 6 (campus and 5 buildings) and 3
        for view_model, entity_field, count in ((PropertyView, "property_id", 12), (TaxLotView, "taxlot_id", 9)):
            early, late = (
                set(view_model.objects.filter(cycle__organization=org, cycle__name=name).values_list(entity_field, flat=True))
                for name in ("2022 Annual", "2023 Annual")
            )
            self.assertEqual(len(early), count)
            self.assertEqual(early, late)

        campus_buildings = PropertyView.objects.filter(cycle__organization=org, property__parent_property__isnull=False)
        self.assertEqual(campus_buildings.count(), 10)

    def test_records_are_carried_across_cycles(self):
        self._assert_records_carried_across_cycles(audit_depth=2)

    def test_records_are_carried_across_cycles_without_audit_history(self):
        self._assert_records_carried_across_cycles(audit_depth=0)

    def test_records_have_history_and_can_be_edited(self):
        for audit_depth in (0, 1):
            with self.subTest(audit_depth=audit_depth):
                org = self._run("2022", audit_depth=audit_depth)
                user, _ = User.objects.get_or_create(username="sample@example.com", email="sample@example.com", is_superuser=True)
                org.add_member(user, org.root.id)
                self.client.force_login(user)

                # the second run can reuse every record from the first, so each depth saves a different address
                for view_model, endpoint in ((PropertyView, "properties"), (TaxLotView, "taxlots")):
                    view = view_model.objects.filter(cycle__organization=org).latest("pk")
                    history, _ = view.state.history()
                    self.assertEqual(len(history), 1)

                    response = self.client.put(
                        f"/api/v3/{endpoint}/{view.pk}/?organization_id={org.pk}",
                        data=json.dumps({"state": {"address_line_1": f"{audit_depth + 1} Edited St"}}),
                        content_type="application/json",
                    )
                    self.assertEqual(response.status_code, 200, response.content)

    def test_audit_history_continues_from_an_edited_record(self):
        org = self._run("2022", audit_depth=0)
        user = User.objects.create_superuser(username="sample@example.com", email="sample@example.com")
        org.add_member(user, org.root.id)
        self.client.force_login(user)

        for view_model, log_model, update_views, endpoint in (
            (PropertyView, PropertyAuditLog, update_property_views, "properties"),
            (TaxLotView, TaxLotAuditLog, update_taxlot_views, "taxlots"),
        ):
            with self.subTest(endpoint):
                view = view_model.objects.filter(cycle__organization=org).latest("pk")
                response = self.client.put(
                    f"/api/v3/{endpoint}/{view.pk}/?organization_id={org.pk}",
                    data=json.dumps({"state": {"address_line_1": "1 Edited St"}}),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 200, response.content)

                # what the command does when it is run again and finds this record
                view.refresh_from_db()
                edit_log = log_model.objects.get(state=view.state)
                update_views([view], 1)
                self.assertEqual(log_model.objects.get(state=view.state).parent1, edit_log)
                history, _ = view.state.history()
                self.assertEqual(len(history), 1)
