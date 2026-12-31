"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Tests that what the SEED Agent knows about one building never reaches an answer about another building of the same organization:
its documents, record, elements, recorded measures and meters, and what a user restricted to one building can reach.

The buildings' documents are created one after the other, so that the last passage of one has the id just before the first passage
of the next. A lookup of the "passage before" or "after" that went by id instead of by document would cross from one building into
the other there.
"""

import json
from datetime import date
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from seed.agent.advisor import Advisor, build_profile
from seed.agent.documents import index_document
from seed.agent.property_agent import property_record_text, source_events
from seed.agent.retrieval import CONTEXT_CHARS, PROPERTY_DOCUMENTS, build_passages, property_chunks, retrieve
from seed.models import Cycle, InventoryDocument, InventoryDocumentChunk, Measure, Meter, TaxLotProperty, Uniformat
from seed.models.property_measures import PropertyMeasure
from seed.test_helpers.fake import (
    FakeElementFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
    FakeTaxLotFactory,
    FakeTaxLotViewFactory,
)
from seed.tests.test_agent import FakeLLM, read_events
from seed.tests.util import AccessLevelBaseTestCase

FILLER = "The corridor lighting is uniform and the doors are painted grey. " * 20  # about 1,300 characters, a passage of its own
ALPHA_NOTE = "ALPHA-NOTE-4410: the Alpha Annex boiler plant has two cast iron boilers."
BRAVO_SECRET = "BRAVO-SECRET-7731: the Bravo Tower boiler plant is a steam plant."
BRAVO_WORDS = ("BRAVO-SECRET", "Bravo Tower", "Bravoville", "bravo-audit.idf", "Bravo secret boiler", "Bravo secret measure")
ALPHA_WORDS = ("ALPHA-NOTE", "Alpha Annex", "Alphaburg", "alpha-audit.idf", "Alpha chiller")
QUESTION = '{"question": "the boiler plant", "queries": ["boiler plant", "boilers"]}'


@override_settings(SEED_AGENT_ENABLED=True)
class BuildingIsolationTestCase(AccessLevelBaseTestCase):
    """Alpha Annex, Bravo Tower and an empty Charlie Court in one organization, with the user allowed to see all of them"""

    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        self.alpha = self.add_view("Alpha Annex", "Alphaburg", self.org.root)
        self.bravo = self.add_view("Bravo Tower", "Bravoville", self.org.root)
        self.charlie = self.add_view("Charlie Court", "Charlietown", self.org.root)
        # Alpha's document first, Bravo's right after it
        self.alpha_document = self.add_document(self.alpha, "alpha-audit.idf", FILLER * 3 + ALPHA_NOTE)
        self.bravo_document = self.add_document(self.bravo, "bravo-audit.idf", BRAVO_SECRET + " " + FILLER * 3)

        factory = FakeElementFactory(organization=self.org)
        factory.get_element(property=self.alpha.property, code=Uniformat.objects.get(code="D3030"), description="Alpha chiller")
        factory.get_element(property=self.bravo.property, code=Uniformat.objects.get(code="D302001"), description="Bravo secret boiler")
        measure = Measure.objects.create(
            organization=self.org, name="bravo", display_name="Bravo secret measure", category="boilers", category_display_name="Boilers"
        )
        PropertyMeasure.objects.create(
            measure=measure, property_measure_name="Bravo secret measure", property_state=self.bravo.state, implementation_status=3
        )
        Meter.objects.create(property=self.bravo.property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)

        self.llm = FakeLLM(chat_replies=[QUESTION] * 8)
        for target in ("seed.agent.property_agent.AgentLLM", "seed.agent.advisor.AgentLLM"):
            patcher = mock.patch(target, return_value=self.llm)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add_view(self, name, city, access_level_instance, cycle=None, prprty=None):
        prprty = prprty or FakePropertyFactory(organization=self.org).get_property(access_level_instance=access_level_instance)
        state = FakePropertyStateFactory(organization=self.org).get_property_state(property_name=name, city=city, site_eui=100)
        return FakePropertyViewFactory(organization=self.org).get_property_view(prprty=prprty, cycle=cycle or self.cycle, state=state)

    @staticmethod
    def add_document(view, filename, text):
        document = InventoryDocument.objects.create(
            property=view.property, filename=filename, file_type=InventoryDocument.IDF, file=SimpleUploadedFile(filename, text.encode())
        )
        assert index_document(document, FakeLLM()) == "indexed"
        return document

    def url(self, name, view):
        return reverse(f"api:v4:agent-{name}", kwargs={"property_view_id": view.id}) + f"?organization_id={self.org.id}"

    def ask(self, view, question="Where is the boiler plant?"):
        response = self.client.post(
            self.url("ask-property", view), data=json.dumps({"question": question}), content_type="application/json"
        )
        return read_events(response)

    @staticmethod
    def assert_none_of(words, *haystacks):
        text = " ".join(json.dumps(haystack, default=str) for haystack in haystacks)
        for word in words:
            assert word not in text, f"{word!r} reached an answer about another building"


class DocumentIsolationTests(BuildingIsolationTestCase):
    def test_the_setup_puts_one_buildings_last_passage_right_before_the_next_ones_first(self):
        last_of_alpha = InventoryDocumentChunk.objects.filter(document=self.alpha_document).order_by("seq").last()
        first_of_bravo = InventoryDocumentChunk.objects.filter(document=self.bravo_document).order_by("seq").first()

        self.assertGreater(self.alpha_document.chunks.count(), 2)
        self.assertEqual(first_of_bravo.id, last_of_alpha.id + 1)
        self.assertIn("ALPHA-NOTE", last_of_alpha.text)
        self.assertIn("BRAVO-SECRET", first_of_bravo.text)

    def test_the_passages_of_a_building_are_only_its_own_even_next_to_another_buildings(self):
        for view, document, other_words in (
            (self.alpha, self.alpha_document, BRAVO_WORDS),
            (self.bravo, self.bravo_document, ALPHA_WORDS),
        ):
            for semantic in (True, False):
                with self.subTest(building=view.state.property_name, semantic_search=semantic):
                    passages, _ = retrieve(view.property, FakeLLM(semantic=semantic), "the boiler plant", ["boiler plant"])

                    self.assertTrue(passages)
                    self.assertEqual({passage.owner_id for passage in passages}, {document.id})
                    self.assert_none_of(other_words, [passage.text for passage in passages])
        # the best passage is the one at the edge, and the passage before or after it is brought along from its own document
        alpha_passages, _ = retrieve(self.alpha.property, FakeLLM(), "the boiler plant", ["boiler plant"])
        self.assertIn("ALPHA-NOTE", alpha_passages[0].text)
        self.assertGreater(len(alpha_passages[0].text), 1500)

    def test_passages_are_built_only_from_the_scope_they_are_given(self):
        last_of_alpha = InventoryDocumentChunk.objects.filter(document=self.alpha_document).order_by("seq").last()
        first_of_bravo = InventoryDocumentChunk.objects.filter(document=self.bravo_document).order_by("seq").first()

        passages = build_passages(
            property_chunks(self.alpha.property), [last_of_alpha.id, first_of_bravo.id], PROPERTY_DOCUMENTS, CONTEXT_CHARS
        )

        self.assertEqual({passage.owner_id for passage in passages}, {self.alpha_document.id})
        self.assert_none_of(BRAVO_WORDS, [passage.text for passage in passages])

    def test_the_best_passage_comes_first_wherever_in_its_document_it_is(self):
        echo = self.add_view("Echo Manual", "Echoville", self.org.root)
        document = InventoryDocument.objects.create(
            property=echo.property, filename="manual.pdf", file_type=InventoryDocument.PDF, indexed_at=timezone.now()
        )
        texts = {seq: f"[page {seq}] " + f"word{seq} " * 150 for seq in range(1, 41)}
        ids = {
            seq: InventoryDocumentChunk.objects.create(document=document, seq=seq, page=seq, text=text).id for seq, text in texts.items()
        }
        chunks = property_chunks(echo.property)

        # the best is late in the document, and the second best early
        passages = build_passages(chunks, [ids[30], ids[5]], PROPERTY_DOCUMENTS, 3000)
        self.assertEqual(passages[0].page, 30)
        self.assertIn("[page 30]", passages[0].text)
        self.assertLessEqual(sum(len(passage.text) for passage in passages), 3000)

        # the best is at the end of a long run of passages, which is cut before it and not at it
        passages = build_passages(chunks, [ids[30], ids[28], ids[26]], PROPERTY_DOCUMENTS, 3000)
        self.assertEqual(passages[0].page, 30)
        self.assertIn(texts[30], passages[0].text)

        # with room for all, everything is kept
        passages = build_passages(chunks, [ids[30], ids[5]], PROPERTY_DOCUMENTS, 100_000)
        self.assertEqual([passage.page for passage in passages], [30, 5])
        self.assertTrue(all(texts[seq] in passages[0].text for seq in (29, 30, 31)))
        # what is shown of a source is from the page it is cited by
        self.assertTrue(source_events("record", passages)[1]["excerpt"].startswith("[page 30]"))

    def test_a_credential_whose_label_is_on_the_page_before_is_masked(self):
        echo = self.add_view("Echo Manual", "Echoville", self.org.root)
        document = InventoryDocument.objects.create(
            property=echo.property, filename="manual.pdf", file_type=InventoryDocument.PDF, indexed_at=timezone.now()
        )
        key = "-----BEGIN PRIVATE KEY-----\nabc"
        for start, (label, value) in enumerate((("The BAS password:", "hunter2secret"), (key, "hunter2secret\n-----END PRIVATE KEY-----"))):
            ids = [
                InventoryDocumentChunk.objects.create(document=document, seq=start * 10 + seq, page=seq, text=text).id
                for seq, text in enumerate((f"{'before ' * 150}{label}", f"{value} [page 1] {'after ' * 150}", "next " * 150))
            ]
            for budget in (1000, 100_000):
                with self.subTest(label=label, budget=budget):
                    passages = build_passages(property_chunks(echo.property), [ids[1]], PROPERTY_DOCUMENTS, budget)
                    self.assertNotIn("hunter2secret", passages[0].text)
                    excerpt = source_events("record", passages)[1]["excerpt"]
                    self.assertTrue(excerpt.startswith("[REDACTED] [page 1] after"), excerpt[:80])

    def test_the_documents_of_one_building_are_not_run_together_either(self):
        delta = self.add_view("Delta Hall", "Deltaville", self.org.root)
        first = self.add_document(delta, "delta-1.idf", FILLER * 3 + "DELTA-ONE-TAIL")
        second = self.add_document(delta, "delta-2.idf", "DELTA-TWO-HEAD " + FILLER * 3)
        self.assertEqual(
            InventoryDocumentChunk.objects.filter(document=second).order_by("seq").first().id,
            InventoryDocumentChunk.objects.filter(document=first).order_by("seq").last().id + 1,
        )

        passages, _ = retrieve(delta.property, FakeLLM(), "DELTA-ONE-TAIL", ["DELTA-ONE-TAIL"])

        self.assertEqual({passage.owner_id for passage in passages if "DELTA-ONE-TAIL" in passage.text}, {first.id})
        self.assertFalse([passage for passage in passages if passage.owner_id == first.id and "DELTA-TWO-HEAD" in passage.text])

    def test_a_question_about_one_building_shows_nothing_of_another(self):
        for view, own_documents, other_words in (
            (self.alpha, {self.alpha_document.id}, BRAVO_WORDS),
            (self.bravo, {self.bravo_document.id}, ALPHA_WORDS),
        ):
            with self.subTest(building=view.state.property_name):
                self.llm.stream_calls.clear()

                events = self.ask(view)

                self.assertEqual(events[-1]["type"], "done")
                sources = next(event["sources"] for event in events if event["type"] == "sources")
                self.assertEqual({source["document_id"] for source in sources if source["kind"] == "document"}, own_documents)
                self.assert_none_of(other_words, events, self.llm.stream_calls)

    def test_a_building_without_documents_gets_none_of_the_others(self):
        events = self.ask(self.charlie)

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual([source["kind"] for source in sources], ["property"])
        self.assert_none_of((*BRAVO_WORDS, *ALPHA_WORDS), events, self.llm.stream_calls)

    def test_the_documents_list_and_the_reindex_belong_to_the_building(self):
        listing = self.client.get(self.url("documents", self.alpha)).json()
        self.assertEqual([document["filename"] for document in listing["documents"]], ["alpha-audit.idf"])
        self.assert_none_of(BRAVO_WORDS, listing)

        with mock.patch("seed.agent.tasks.index_inventory_document") as task:
            response = self.client.post(self.url("reindex", self.alpha), data="{}", content_type="application/json")

        self.assertEqual(response.status_code, 202)
        task.delay.assert_called_once_with(self.alpha_document.id)

    def test_the_same_building_in_another_cycle_keeps_its_documents_and_only_its_own(self):
        other_cycle = Cycle.objects.create(organization=self.org, name="2024", start=date(2024, 1, 1), end=date(2024, 12, 31))
        alpha_2024 = self.add_view("Alpha Annex", "Alphaburg", self.org.root, cycle=other_cycle, prprty=self.alpha.property)

        events = self.ask(alpha_2024)

        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual({source["document_id"] for source in sources if source["kind"] == "document"}, {self.alpha_document.id})
        self.assert_none_of(BRAVO_WORDS, events, self.llm.stream_calls)


class RecordIsolationTests(BuildingIsolationTestCase):
    def test_the_record_of_a_building_is_its_own(self):
        record = property_record_text(self.alpha)

        self.assertIn("Alphaburg", record)
        self.assert_none_of((*BRAVO_WORDS, "Charlietown"), record)

    def test_the_record_is_the_state_of_the_view_not_of_the_same_building_in_another_cycle(self):
        other_cycle = Cycle.objects.create(organization=self.org, name="2024", start=date(2024, 1, 1), end=date(2024, 12, 31))
        alpha_2024 = self.add_view("Alpha Annex", "Alphaville2024", self.org.root, cycle=other_cycle, prprty=self.alpha.property)

        self.assertIn("Alphaburg", property_record_text(self.alpha))
        self.assert_none_of(("Alphaville2024",), property_record_text(self.alpha))
        self.assertIn("Alphaville2024", property_record_text(alpha_2024))
        self.assert_none_of(("Alphaburg",), property_record_text(alpha_2024))

    def test_what_belongs_to_a_tax_lot_paired_with_the_building_is_not_in_its_record(self):
        taxlot = FakeTaxLotFactory(organization=self.org).get_taxlot(access_level_instance=self.org.root)
        taxlot_view = FakeTaxLotViewFactory(organization=self.org).get_taxlot_view(
            taxlot=taxlot, cycle=self.cycle, jurisdiction_tax_lot_id="TAXLOT-SECRET-9921", address_line_1="9921 Taxlot Street"
        )
        TaxLotProperty.objects.create(property_view=self.alpha, taxlot_view=taxlot_view, cycle=self.cycle)

        record = property_record_text(self.alpha)
        events = self.ask(self.alpha)

        self.assert_none_of(("TAXLOT-SECRET", "Taxlot Street"), record, events, self.llm.stream_calls)

    def test_a_conversation_sent_by_the_client_is_the_only_memory_and_the_server_keeps_none(self):
        body = {"question": "boiler?", "history": [{"role": "assistant", "content": "A-SECRET-HISTORY about Alpha Annex"}]}
        read_events(self.client.post(self.url("ask-property", self.alpha), data=json.dumps(body), content_type="application/json"))
        self.assertIn("A-SECRET-HISTORY", json.dumps(self.llm.stream_calls))
        self.llm.stream_calls.clear()

        self.ask(self.bravo)

        self.assert_none_of(("A-SECRET-HISTORY",), self.llm.stream_calls)

    def test_the_prompt_of_a_question_carries_only_the_asked_buildings_record(self):
        self.ask(self.alpha)

        prompt = json.dumps(self.llm.stream_calls)
        self.assertIn("Alphaburg", prompt)
        self.assert_none_of(("Bravoville", "Charlietown", "Charlie Court"), prompt)


class AdvisorIsolationTests(BuildingIsolationTestCase):
    def advise(self, view):
        return list(Advisor().advise(view))

    def test_the_advisor_reads_only_the_systems_measures_and_documents_of_its_building(self):
        events = self.advise(self.alpha)

        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertEqual([component["description"] for component in advisor["components"]], ["Alpha chiller"])
        self.assertEqual(advisor["recorded_measures"], [])
        self.assert_none_of(BRAVO_WORDS, events, self.llm.stream_calls)

    def test_what_is_missing_is_judged_for_the_building_alone(self):
        # Alpha and Bravo have documents and Bravo has a meter, but Charlie has neither
        profile = build_profile(self.charlie)

        self.assertIn("Energy meter data", profile.missing)
        self.assertIn("Documents such as an energy audit", profile.missing)
        self.assertEqual(profile.recorded_measures, [])
        self.assertTrue(profile.assumed_systems)

        self.assertNotIn("Energy meter data", build_profile(self.bravo).missing)
        self.assertIn("Energy meter data", build_profile(self.alpha).missing)
        self.assertEqual(build_profile(self.bravo).recorded_measures, ["Bravo secret measure (Selected)"])

    def test_an_advisor_report_for_a_building_without_data_has_nothing_of_the_others(self):
        events = self.advise(self.charlie)

        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertTrue(advisor["assumed_systems"])
        self.assert_none_of((*BRAVO_WORDS, *ALPHA_WORDS), events, self.llm.stream_calls)


class IdCollisionTests(BuildingIsolationTestCase):
    """Rows of different tables share numbers: a join on the wrong id (a view's, a state's, a property's) would mix buildings"""

    def next_ids(self, **tables):
        """Make the next row of each table get the number; the sequences are put back afterwards (a sequence is never rolled back)"""
        with connection.cursor() as cursor:
            for table, number in tables.items():
                cursor.execute("SELECT pg_get_serial_sequence(%s, 'id')", [table])
                sequence = cursor.fetchone()[0]
                cursor.execute("SELECT last_value FROM pg_sequences WHERE schemaname || '.' || sequencename = %s", [sequence])
                self.addCleanup(self.restore_sequence, sequence, cursor.fetchone()[0])
                cursor.execute("SELECT setval(%s, %s, false)", [sequence, number])

    @staticmethod
    def restore_sequence(sequence, last_value):
        with connection.cursor() as cursor:
            # a sequence that was never used has no last value
            cursor.execute("SELECT setval(%s, %s, %s)", [sequence, last_value or 1, last_value is not None])

    def test_a_building_whose_state_and_view_ids_equal_another_buildings_property_id_gets_none_of_its_data(self):
        number = 1_000_000 + max(self.alpha.pk, self.alpha.state.pk, self.bravo.property.pk)
        self.next_ids(seed_property=number)
        victim = self.add_view("Collide Victim", "Victimville", self.org.root)
        self.assertEqual(victim.property.pk, number)
        FakeElementFactory(organization=self.org).get_element(
            property=victim.property, code=Uniformat.objects.get(code="D302001"), description="Collide secret boiler"
        )
        self.add_document(victim, "collide-audit.idf", "COLLIDE-SECRET-3308: the victim boiler plant is hidden.")
        Meter.objects.create(property=victim.property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)
        self.next_ids(seed_propertystate=number, seed_propertyview=number)
        asked = self.add_view("Collide Asked", "Askedton", self.org.root)
        self.assertEqual((asked.state.pk, asked.pk), (number, number))

        events = list(Advisor().advise(asked))
        profile = build_profile(asked)
        record = property_record_text(asked)
        passages, _ = retrieve(asked.property, FakeLLM(), "boiler plant", ["boiler plant"])

        advisor = next(event for event in events if event["type"] == "advisor")
        self.assertTrue(advisor["assumed_systems"])
        self.assertEqual(profile.components, [])
        self.assertIn("Energy meter data", profile.missing)
        self.assertEqual(passages, [])
        self.assert_none_of(("COLLIDE-SECRET", "Collide secret", "Victimville", "collide-audit"), events, self.llm.stream_calls, record)
        self.assertEqual(self.ask(asked)[-1]["type"], "done")
        self.assert_none_of(("COLLIDE-SECRET", "Victimville"), self.llm.stream_calls)


class AccessLevelIsolationTests(BuildingIsolationTestCase):
    def setUp(self):
        super().setUp()
        # Alpha is in the child access level, which the member below is restricted to; Bravo is at the root, above it
        self.restricted = self.add_view("Restricted Annex", "Restrictedton", self.child_level_instance)
        self.restricted_document = self.add_document(self.restricted, "restricted-audit.idf", "The restricted boiler plant is quiet.")
        self.login_as_child_member()

    def test_a_user_restricted_to_one_building_gets_that_building_and_nothing_of_the_others(self):
        events = self.ask(self.restricted)

        self.assertEqual(events[-1]["type"], "done")
        sources = next(event["sources"] for event in events if event["type"] == "sources")
        self.assertEqual({source["document_id"] for source in sources if source["kind"] == "document"}, {self.restricted_document.id})
        self.assert_none_of((*BRAVO_WORDS, *ALPHA_WORDS), events, self.llm.stream_calls)

    def test_a_user_restricted_to_one_building_cannot_ask_about_another(self):
        self.llm.stream_calls.clear()

        for response in (
            self.client.post(
                self.url("ask-property", self.bravo), data=json.dumps({"question": "boiler?"}), content_type="application/json"
            ),
            self.client.post(self.url("advise-property", self.bravo), data="{}", content_type="application/json"),
            self.client.get(self.url("documents", self.bravo)),
        ):
            self.assertIn(response.status_code, (403, 404))
            content = response.getvalue() if hasattr(response, "getvalue") else b"".join(response.streaming_content)
            self.assertNotIn(b"BRAVO", content)
        self.assertEqual(self.llm.stream_calls, [])

    def test_a_building_out_of_reach_looks_exactly_like_one_that_does_not_exist(self):
        for name, method in (("ask-property", "post"), ("advise-property", "post"), ("documents", "get"), ("reindex", "post")):
            with self.subTest(endpoint=name):
                responses = []
                for view_id in (self.bravo.id, 987_654_321):
                    url = reverse(f"api:v4:agent-{name}", kwargs={"property_view_id": view_id}) + f"?organization_id={self.org.id}"
                    extra = {"data": json.dumps({"question": "boiler?"}), "content_type": "application/json"} if method == "post" else {}
                    with mock.patch("seed.agent.tasks.index_inventory_document") as task:
                        response = getattr(self.client, method)(url, **extra)
                    task.delay.assert_not_called()
                    responses.append((response.status_code, response.getvalue()))
                self.assertEqual(responses[0], responses[1])
        self.assertEqual(self.llm.stream_calls, [])

    def test_the_agent_settings_count_only_the_documents_of_the_buildings_the_user_may_see(self):
        url = reverse("api:v4:agent-knowledge-config") + f"?organization_id={self.org.id}"

        restricted = self.client.get(url).json()["documents"]

        self.assertEqual(restricted["documents"], 1)
        self.assertEqual(restricted["contexts"], self.restricted_document.chunks.count())
        self.login_as_root_owner()
        everything = self.client.get(url).json()["documents"]
        self.assertEqual(everything["documents"], 3)
        self.assertEqual(
            everything["contexts"],
            self.restricted_document.chunks.count() + self.alpha_document.chunks.count() + self.bravo_document.chunks.count(),
        )
