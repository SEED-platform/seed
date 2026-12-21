"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Inventory questions about labels, alone or with other conditions ("buildings that complied and have over 100,000 ft²")
"""

import json
from datetime import date

from django.test import SimpleTestCase

from seed.agent.org_agent import LABEL_FIELD, Field, OrgAgent, PlanError, build_fields, parse_plan
from seed.models import Column, Cycle, StatusLabel, User
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization

LABELS = {"compliant": (1, "Compliant"), "violation": (2, "Violation"), "high eui": (3, "High EUI")}


class LabelPlanTests(SimpleTestCase):
    def setUp(self):
        self.fields = {LABEL_FIELD: Field(LABEL_FIELD, "Labels applied to the building", "label", labels=LABELS)}

    def plan(self, *conditions):
        return parse_plan(json.dumps({"conditions": list(conditions)}), self.fields)

    def test_labels_are_matched_by_name_whatever_the_case(self):
        plan = self.plan({"field": LABEL_FIELD, "op": "has_label", "value": ["compliant", "HIGH  EUI", "Compliant"]})
        self.assertEqual(plan.conditions[0].value, [(1, "Compliant"), (3, "High EUI")])
        self.assertEqual(self.plan({"field": LABEL_FIELD, "op": "not_label", "value": "Violation"}).conditions[0].value, [(2, "Violation")])

    def test_a_label_the_organization_does_not_have_is_refused_so_the_model_can_try_again(self):
        with self.assertRaisesMessage(PlanError, "no label “Complied”") as raised:
            self.plan({"field": LABEL_FIELD, "op": "has_label", "value": ["Complied"]})
        self.assertTrue(raised.exception.retry)

    def test_only_the_label_operators_go_with_labels(self):
        with self.assertRaisesMessage(PlanError, "I can't use “contains”"):
            self.plan({"field": LABEL_FIELD, "op": "contains", "value": "Compliant"})


class LabelQuestionTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.compliant = StatusLabel.objects.get(super_organization=self.org, name="Compliant")
        self.violation = StatusLabel.objects.get(super_organization=self.org, name="Violation")
        self.views = {}
        for name, gfa, labels in (
            ("Alpha Tower", 150_000, [self.compliant]),
            ("Beta Plaza", 50_000, [self.compliant]),
            ("Gamma Hall", 200_000, [self.violation]),
            ("Delta Center", 120_000, []),
            ("Epsilon Annex", 300_000, [self.compliant, self.violation]),
        ):
            prprty = FakePropertyFactory(organization=self.org).get_property(access_level_instance=self.org.root)
            state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name=name, gross_floor_area=gfa)
            view = FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=self.cycle, state=state)
            view.labels.add(*labels)
            self.views[name] = view
        gfa = Column.objects.get(organization=self.org, table_name="PropertyState", column_name="gross_floor_area")
        self.gfa_id = f"gross_floor_area_{gfa.id}"

    def ask(self, *conditions, question="Which buildings complied and have over 100,000 ft²?"):
        llm = FakeLLM(chat_replies=[json.dumps({"conditions": list(conditions)})])
        events = list(OrgAgent(llm).ask(self.org, self.org.root, self.cycle, question, []))
        result = next(event for event in events if event["type"] == "result")
        return result, llm

    def names(self, result):
        by_id = {view.id: name for name, view in self.views.items()}
        return sorted(by_id[view_id] for view_id in result["view_ids"])

    def test_the_model_is_offered_the_organizations_labels(self):
        fields = build_fields(self.org, "Which buildings complied?")
        self.assertIn("“Compliant”", fields[LABEL_FIELD].label)
        self.assertIn("“Violation”", fields[LABEL_FIELD].label)

    def test_a_label_combines_with_a_condition_on_a_column(self):
        result, llm = self.ask(
            {"field": LABEL_FIELD, "op": "has_label", "value": ["Compliant"]},
            {"field": self.gfa_id, "op": ">", "value": 100_000},
        )

        self.assertEqual(self.names(result), ["Alpha Tower", "Epsilon Annex"])
        self.assertFalse(result["exact"])  # the grid's filter model can't hold labels, so the ids say which buildings
        self.assertEqual(result["interpretation"][0], {"kind": "label", "text": "Labeled “Compliant”"})
        self.assertIn(self.gfa_id, result["filter_model"])
        facts = json.loads(llm.stream_calls[0][-1]["content"].split("Facts:\n", 1)[1])
        self.assertEqual({match["name"]: match["labels"] for match in facts["top_matches"]}["Epsilon Annex"], ["Compliant", "Violation"])

    def test_any_of_several_labels_and_none_of_them(self):
        result, _ = self.ask({"field": LABEL_FIELD, "op": "has_label", "value": ["Compliant", "Violation"]})
        self.assertEqual(self.names(result), ["Alpha Tower", "Beta Plaza", "Epsilon Annex", "Gamma Hall"])

        result, _ = self.ask({"field": LABEL_FIELD, "op": "not_label", "value": ["Violation"]})
        self.assertEqual(self.names(result), ["Alpha Tower", "Beta Plaza", "Delta Center"])

    def test_two_labels_that_must_both_apply(self):
        result, _ = self.ask(
            {"field": LABEL_FIELD, "op": "has_label", "value": ["Compliant"]},
            {"field": LABEL_FIELD, "op": "has_label", "value": ["Violation"]},
        )
        self.assertEqual(self.names(result), ["Epsilon Annex"])

    def test_another_organizations_label_of_the_same_name_is_not_this_ones(self):
        other_org, _, _ = create_organization(User.objects.create_user("labels-other@demo.com", password="x"), "labels-other")
        theirs = StatusLabel.objects.get(super_organization=other_org, name="Compliant")
        self.assertNotEqual(theirs.id, self.compliant.id)
        fields = build_fields(self.org, "complied")
        self.assertEqual(fields[LABEL_FIELD].labels["compliant"][0], self.compliant.id)
