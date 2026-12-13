"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.db import models, transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from seed.models import Property


class InventoryDocument(models.Model):
    UNKNOWN = 0
    PDF = 1
    OSM = 2
    IDF = 3
    DXF = 4

    FILE_TYPES = ((UNKNOWN, "Unknown"), (PDF, "PDF"), (OSM, "OSM"), (IDF, "IDF"), (DXF, "DXF"))
    ALLOWED_EXTENSIONS = ["pdf", "osm", "idf", "dxf"]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="inventory_documents", null=True, blank=True)

    created = models.DateTimeField(auto_now_add=True)
    file = models.FileField(upload_to="inventory_documents", max_length=500, blank=True, null=True)
    file_type = models.IntegerField(choices=FILE_TYPES, default=UNKNOWN)
    filename = models.CharField(blank=True, max_length=255)

    # Set when the SEED Agent has read the document (see seed.agent.documents); the error explains an unreadable one
    indexed_at = models.DateTimeField(null=True, blank=True)
    index_requested_at = models.DateTimeField(null=True, blank=True)
    index_error = models.CharField(blank=True, default="", max_length=500)

    def __str__(self):
        return f"Inventory Document - {self.pk}"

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


class InventoryDocumentChunk(models.Model):
    """
    A passage of text from an inventory document, kept for the SEED Agent's search (see seed.agent). Only read through a
    property's own documents (`document__property`), so a question about one property never reaches another's text.
    """

    document = models.ForeignKey(InventoryDocument, on_delete=models.CASCADE, related_name="chunks")
    seq = models.PositiveIntegerField()
    page = models.PositiveIntegerField(null=True, blank=True)
    text = models.TextField()
    # float32 vector from the model named by `embedding_id`; vectors of different models are never compared
    embedding = models.BinaryField(null=True, blank=True)
    embedding_id = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["document_id", "seq"]
        constraints = [models.UniqueConstraint(fields=["document", "seq"], name="inventory_document_chunk_unique_seq")]


@receiver(post_save, sender=InventoryDocument)
def queue_agent_indexing(sender, instance, created, **kwargs):
    """Have the SEED Agent read a new document, once the upload is saved (never fails the upload)"""
    if not (created and settings.SEED_AGENT_ENABLED and instance.file):
        return
    from seed.agent.indexing import queue_documents
    from seed.models.agent import OrganizationAgent

    # An organization whose owner switched the agent off keeps its documents out of the model server's reach
    if not OrganizationAgent.is_available(instance.property.organization):
        return
    transaction.on_commit(lambda: queue_documents([instance.pk]))
