"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

How the SEED Agent finds data quickly: stored full-text vectors, cached embeddings, a default read once, ranking in SQL
"""

from datetime import date
from unittest import mock

import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from seed.agent import retrieval
from seed.agent.columns import DEFAULT_COLUMNS, PercentileCont, column_percentile, rank_columns
from seed.agent.documents import Piece, embed_chunks, index_document
from seed.agent.knowledge import DefaultKnowledge, add_defaults, index_source
from seed.agent.property_agent import property_record_text
from seed.agent.retrieval import keyword_ranking, knowledge_chunks, vector_rankings
from seed.agent.search import evidence, mentioning
from seed.models import (
    AgentKnowledgeChunk,
    AgentKnowledgeSource,
    Column,
    Cycle,
    InventoryDocument,
    InventoryDocumentChunk,
    Meter,
    MeterReading,
    PropertyView,
    User,
)
from seed.test_helpers.fake import FakePropertyFactory, FakePropertyStateFactory, FakePropertyViewFactory
from seed.tests.test_agent import FakeLLM, local
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


def column(name, display_name=None, description=""):
    return {"column_name": name, "display_name": display_name or name.replace("_", " ").title(), "column_description": description}


class ColumnRankingTests(SimpleTestCase):
    columns = [
        column("gross_floor_area"),
        column("year_built"),
        column("total_ghg_emissions", "Total GHG Emissions"),
        column("custom_7", "Custom 7", "Chiller tonnage from the audit"),
        column("site_eui", "Site EUI"),
    ]

    def first(self, question):
        return rank_columns(self.columns, question, 3)[0]["column_name"]

    def test_everyday_words_find_the_columns_they_mean(self):
        self.assertEqual(self.first("Which buildings are large?"), "gross_floor_area")
        self.assertEqual(self.first("Show me the oldest buildings"), "year_built")
        self.assertEqual(self.first("Which buildings emit the most carbon?"), "total_ghg_emissions")
        self.assertEqual(self.first("Which buildings are least efficient?"), "site_eui")

    def test_a_columns_description_counts_after_its_name(self):
        self.assertEqual(self.first("Which buildings have a big chiller tonnage?"), "custom_7")

    def test_a_percentile_is_a_fraction(self):
        with pytest.raises(ValueError, match="between 0 and 1"):
            PercentileCont("site_eui", 1.5)


@override_settings(SEED_AGENT_ENABLED=True)
class SpeedTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = Cycle.objects.create(organization=self.org, name="2023", start=date(2023, 1, 1), end=date(2023, 12, 31))
        other_owner = User.objects.create_user("speed-other@demo.com", password="test_pass")
        self.other_org, _, _ = create_organization(other_owner, "speed-other-org")

    def view(self, name="Tower", organization=None, **state_fields):
        organization = organization or self.org
        prprty = FakePropertyFactory(organization=organization).get_property(access_level_instance=organization.root)
        state = FakePropertyStateFactory(organization=organization).get_property_state(property_name=name, **state_fields)
        return FakePropertyViewFactory(organization=organization).get_property_view(prprty=prprty, cycle=self.cycle, state=state)

    def document(self, view, text, name="audit.idf"):
        document = InventoryDocument.objects.create(
            property=view.property, filename=name, file_type=InventoryDocument.IDF, file=SimpleUploadedFile(name, text.encode())
        )
        self.assertEqual(index_document(document, FakeLLM()), "indexed")
        return document

    # P1: the stored full-text vector

    def test_passages_keep_a_full_text_vector_that_keyword_search_uses(self):
        view = self.view()
        document = self.document(view, "Two cast iron boilers heat the building. The chillers were replaced in 2019.")
        chunk = InventoryDocumentChunk.objects.get(document=document)
        self.assertIn("boiler", str(chunk.search_vector))

        # a passage matching both words is fewer than MIN_KEYWORD_RESULTS, so matches for either word top it up
        ids, mode = keyword_ranking(InventoryDocumentChunk.objects.filter(document=document), "boiler chiller")
        self.assertEqual((ids, mode), ([chunk.id], "any"))
        self.assertEqual(keyword_ranking(InventoryDocumentChunk.objects.filter(document=document), "elevator"), ([], "any"))

    def test_the_inventory_search_finds_any_form_of_a_word_in_documents(self):
        tower, annex = self.view("Tower"), self.view("Annex")
        self.document(tower, "The chillers were replaced in 2019 with magnetic bearing units.")
        self.document(annex, "The boiler room is locked.")
        views = PropertyView.objects.filter(pk__in=[tower.pk, annex.pk])

        self.assertEqual(mentioning(views, ["chiller"]), {tower.property_id})
        self.assertEqual(mentioning(views, ["magnetic bearing"]), {tower.property_id})
        # a phrase matches as a phrase, not as its words anywhere
        self.assertEqual(mentioning(views, ["bearing magnetic"]), set())
        self.assertIn("chillers were replaced", evidence(views.filter(pk=tower.pk), ["chiller"])[tower.property_id][0].text)

    # P2: embeddings are kept between questions

    def test_the_vectors_of_a_large_library_are_read_once_until_it_changes(self):
        source = AgentKnowledgeSource.objects.create(organization=self.org, name="Manual", kind=AgentKnowledgeSource.TRM)
        llm = FakeLLM()
        texts = ["Economizers save energy.", "Boilers burn gas.", "Chillers cool water."]
        chunks = AgentKnowledgeChunk.objects.bulk_create(
            [AgentKnowledgeChunk(source=source, seq=seq, text=text) for seq, text in enumerate(texts)]
        )
        embed_chunks(llm, chunks)
        retrieval._matrices.clear()
        library = knowledge_chunks(self.org).filter(source=source)
        source.indexed_at = source.created
        source.save()

        with mock.patch.object(retrieval, "MATRIX_CACHE_MIN_ROWS", 1):
            first = vector_rankings(library, llm, ["economizer"])
            with self.assertNumQueries(1):  # only the size check
                self.assertEqual(vector_rankings(library, llm, ["economizer"]), first)

            added = AgentKnowledgeChunk.objects.create(source=source, seq=3, text="Economizer dampers stick.")
            embed_chunks(llm, [added])
            with self.assertNumQueries(2):  # the size changed, so the vectors are read again
                self.assertIn(added.id, vector_rankings(library, llm, ["economizer"])[0])

    # P3: a default is read once per version

    def default(self, read, version="v1"):
        return {"manual": DefaultKnowledge("manual", "A manual", AgentKnowledgeSource.TRM, "A manual.", read, lambda: version)}

    def test_a_default_read_for_one_organization_is_copied_to_the_next(self):
        read = mock.Mock(return_value=[Piece(1, "", "Economizers save energy in mild weather.")])
        with mock.patch("seed.agent.knowledge.default_sources", return_value=self.default(read)):
            (first,), _ = add_defaults(self.org, ["manual"])
            self.assertEqual(index_source(first, FakeLLM()), "indexed")
            (second,), _ = add_defaults(self.other_org, ["manual"])
            self.assertEqual(index_source(second, FakeLLM()), "indexed")
        read.assert_called_once()
        self.assertEqual(list(second.chunks.values_list("text", flat=True)), ["Economizers save energy in mild weather."])
        second.refresh_from_db()
        self.assertEqual(second.default_version, "v1")
        # each organization still reads only its own rows
        self.assertFalse(knowledge_chunks(self.other_org).filter(source=first).exists())

    def test_a_new_version_of_a_default_is_read_again(self):
        read = mock.Mock(return_value=[Piece(1, "", "Economizers save energy.")])
        with mock.patch("seed.agent.knowledge.default_sources", return_value=self.default(read)):
            (first,), _ = add_defaults(self.org, ["manual"])
            index_source(first, FakeLLM())
        with mock.patch("seed.agent.knowledge.default_sources", return_value=self.default(read, "v2")):
            (second,), _ = add_defaults(self.other_org, ["manual"])
            index_source(second, FakeLLM())
        self.assertEqual(read.call_count, 2)

    def test_an_upload_is_never_copied_to_another_organization(self):
        def upload(organization):
            return AgentKnowledgeSource.objects.create(
                organization=organization,
                name="Notes",
                kind=AgentKnowledgeSource.OTHER,
                file=SimpleUploadedFile("notes.txt", b"Private notes."),
                filename="notes.txt",
            )

        index_source(upload(self.org), FakeLLM())
        with mock.patch("seed.agent.knowledge.copy_chunks") as copy:
            index_source(upload(self.other_org), FakeLLM())
        copy.assert_not_called()

    # P5, P6: work done in the database

    def test_a_percentile_of_a_column_is_computed_in_the_database(self):
        views = [self.view(f"B{value}", site_eui=value) for value in (10, 20, 30, 40)]
        column = next(column for column in Column.retrieve_all(self.org.id, "property") if column["column_name"] == "site_eui")
        queryset = PropertyView.objects.filter(pk__in=[view.pk for view in views])

        self.assertAlmostEqual(column_percentile(queryset, self.org, column, 90), float(np.percentile([10, 20, 30, 40], 90)))
        self.assertIsNone(column_percentile(queryset.none(), self.org, column, 90))

    def test_monthly_usage_can_be_limited_to_some_months(self):
        view = self.view()
        meter = Meter.objects.create(property=view.property, type=Meter.ELECTRICITY, source=Meter.GREENBUTTON)
        for month in range(1, 13):
            MeterReading.objects.create(
                meter=meter, start_time=local(2023, month), end_time=local(2023, month + 1), reading=100, conversion_factor=1
            )
        rows = MeterReading.objects.filter(meter=meter).monthly_usage(local(2023, 1).tzinfo, local(2023, 1), local(2024, 1), months=[7, 8])
        self.assertEqual([row[2].month for row in rows], [7, 8])
        self.assertEqual([round(row[3]) for row in rows], [100, 100])

    # P8: the record lists the usual values first

    def test_the_record_lists_the_default_columns_first(self):
        Column.objects.create(organization=self.org, table_name="PropertyState", column_name="aaa_note", is_extra_data=True)
        view = self.view("Tower", extra_data={"aaa_note": "first by name"}, site_eui=55)
        # room for the default columns only
        with mock.patch("seed.agent.property_agent.RECORD_MAX_VALUES", len(DEFAULT_COLUMNS)):
            text = property_record_text(view)
        self.assertIn("Tower", text)
        self.assertIn("55", text)
        self.assertNotIn("first by name", text)
