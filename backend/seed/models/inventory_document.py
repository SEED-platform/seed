"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models, transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from seed.models import Property
from seed.models.agent import AgentChunk


class InventoryDocument(models.Model):
    UNKNOWN = 0
    PDF = 1
    OSM = 2
    IDF = 3
    DXF = 4
    DOCX = 5
    XML = 6
    TXT = 7
    MD = 8

    # Never remove one: documents keep the type they were saved with (a DXF file has no category that takes it now, but its
    # type is still listed with the property)
    FILE_TYPES = (
        (UNKNOWN, "Unknown"),
        (PDF, "PDF"),
        (OSM, "OSM"),
        (IDF, "IDF"),
        (DXF, "DXF"),
        (DOCX, "DOCX"),
        (XML, "XML"),
        (TXT, "TXT"),
        (MD, "MD"),
    )
    # What an upload may be: the extensions of every category, and DXF, which the legacy UI still uploads
    ALLOWED_EXTENSIONS = ["pdf", "osm", "idf", "dxf", "docx", "xml", "txt", "md"]

    OTHER = 0
    FEASIBILITY_REPORT = 1
    BUILDING_ENERGY_MODEL = 2
    AUDIT_REPORT = 3
    # What a document is, in the order the upload dialog offers them. Keep all four, with these names and extensions.
    CATEGORIES = (
        (BUILDING_ENERGY_MODEL, "Building energy model"),
        (FEASIBILITY_REPORT, "Feasibility Report"),
        (AUDIT_REPORT, "Audit Report"),
        (OTHER, "Other"),
    )
    # The extensions a document of each category may have
    CATEGORY_EXTENSIONS = {
        BUILDING_ENERGY_MODEL: ("idf", "osm"),
        FEASIBILITY_REPORT: ("docx", "pdf"),
        AUDIT_REPORT: ("xml", "pdf", "docx"),
        OTHER: ("txt", "md", "docx", "pdf"),
    }
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="inventory_documents", null=True, blank=True)

    created = models.DateTimeField(auto_now_add=True)
    file = models.FileField(upload_to="inventory_documents", max_length=500, blank=True, null=True)
    file_type = models.IntegerField(choices=FILE_TYPES, default=UNKNOWN)
    filename = models.CharField(blank=True, max_length=255)
    category = models.IntegerField(choices=CATEGORIES, default=OTHER)

    # Set when the SEED Agent has read the document (see seed.agent.documents); the error explains an unreadable one
    indexed_at = models.DateTimeField(null=True, blank=True)
    index_requested_at = models.DateTimeField(null=True, blank=True)
    index_error = models.CharField(blank=True, default="", max_length=500)

    def __str__(self):
        return f"Inventory Document - {self.pk}"

    # a method, since the class's `property` field hides the builtin decorator
    def label(self) -> str:
        """Its file name, after what it is when that is known ("Feasibility Report: study.docx"), as the SEED Agent cites it"""
        names = dict(self.CATEGORIES)
        return f"{names[self.category]}: {self.filename}" if self.category != self.OTHER and self.category in names else self.filename

    @classmethod
    def file_type_of(cls, filename: str) -> int:
        """The file type its extension names, or UNKNOWN"""
        extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        return next((value for value, name in cls.FILE_TYPES if value != cls.UNKNOWN and name.lower() == extension), cls.UNKNOWN)

    @classmethod
    def category_of(cls, extension: str) -> int:
        """
        The category of a document uploaded without one, as the legacy UI does, from its extension: models, audit reports (only
        XML says so) and otherwise Other, which also takes the DXF files of the legacy UI. A feasibility report is always said.
        """
        for category in (cls.BUILDING_ENERGY_MODEL, cls.OTHER, cls.AUDIT_REPORT):
            if extension in cls.CATEGORY_EXTENSIONS[category]:
                return category
        return cls.OTHER

    @classmethod
    def extensions_problem(cls, category: int, extension: str) -> str:
        """Why a file with this extension can't be a document of the category, or "" when it can"""
        allowed = cls.CATEGORY_EXTENSIONS[category]
        if extension in allowed:
            return ""
        shown = [f".{item}" for item in allowed]
        return f"{dict(cls.CATEGORIES)[category]} files must be {', '.join(shown[:-1])} or {shown[-1]} files."

    @classmethod
    def str_to_category(cls, category):
        """An integer or name ("Feasibility Report" or "feasibility_report") of a category, or None if it isn't one"""
        if category is None or category == "":
            return cls.OTHER
        names = {name.lower().replace(" ", "_"): value for value, name in cls.CATEGORIES}
        try:
            value = int(category)
        except (TypeError, ValueError):
            return names.get(str(category).strip().lower().replace(" ", "_"))
        return value if value in dict(cls.CATEGORIES) else None

    @classmethod
    def str_to_file_type(cls, file_type):
        """
        convert an integer or string of the file_type to the integer that will be saved

        :param file_type: integer or string, file type name
        :return: integer, enum integer, or None if it isn't one of FILE_TYPES
        """
        if file_type is None or file_type == "":
            return None

        try:
            value = int(file_type)
        except (TypeError, ValueError):
            return next((value for value, name in cls.FILE_TYPES if name.lower() == str(file_type).lower()), None)
        # out-of-range values would break the detail pages that list the documents
        return value if value in dict(cls.FILE_TYPES) else None


class InventoryDocumentChunk(AgentChunk):
    """A passage of an inventory document, read only through its property's documents (`document__property`)"""

    document = models.ForeignKey(InventoryDocument, on_delete=models.CASCADE, related_name="chunks")

    class Meta:
        ordering = ["document_id", "seq"]
        constraints = [models.UniqueConstraint(fields=["document", "seq"], name="inventory_document_chunk_unique_seq")]
        indexes = [GinIndex(fields=["search_vector"], name="inventory_doc_chunk_search")]


@receiver(post_save, sender=InventoryDocument)
def queue_agent_indexing(sender, instance, created, **kwargs):
    """Have the SEED Agent read a new document, once the upload is saved (never fails the upload)"""
    if not (created and settings.SEED_AGENT_ENABLED and instance.property_id and instance.file):
        return
    from seed.agent.indexing import queue_documents
    from seed.models.agent import OrganizationAgent

    # An organization whose owner switched the agent off keeps its documents out of the model server's reach
    if not OrganizationAgent.is_available(instance.property.organization):
        return
    transaction.on_commit(lambda: queue_documents([instance.pk]))
