"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models, transaction
from django.db.models import F, Func, Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization


def knowledge_upload_path(instance, filename: str) -> str:
    """Where an uploaded source is kept: in a directory of its organization, never beside another organization's files"""
    return f"agent_knowledge/{instance.organization_id}/{filename}"


class AgentChunk(models.Model):
    """A passage of text the SEED Agent searches: of a property's document, or of a reference source"""

    seq = models.PositiveIntegerField()
    page = models.PositiveIntegerField(null=True, blank=True)
    text = models.TextField()
    # float32 vector from the model named by `embedding_id`; vectors of different models are never compared
    embedding = models.BinaryField(null=True, blank=True)
    embedding_id = models.CharField(max_length=255, blank=True, default="")
    # Kept by the database for keyword search (GIN indexed in each table), so a search never re-parses the text
    search_vector = models.GeneratedField(
        expression=Func(F("text"), function="to_tsvector", template="to_tsvector('english'::regconfig, %(expressions)s)"),
        output_field=SearchVectorField(),
        db_persist=True,
    )

    class Meta:
        abstract = True


class OrganizationAgent(models.Model):
    """The SEED Agent of an organization, blank until its owner adds reference knowledge (see seed.agent.knowledge)"""

    organization = models.OneToOneField(Organization, on_delete=models.CASCADE, related_name="agent")
    enabled = models.BooleanField(default=True)
    # Set by a superuser; the owner can't switch the agent back on
    admin_disabled = models.BooleanField(default=False)
    use_reference_library = models.BooleanField(default=True)
    # What members can use, each switched by the owner (see FEATURES)
    property_questions = models.BooleanField(default=True)
    inventory_questions = models.BooleanField(default=True)
    efficiency_advice = models.BooleanField(default=True)
    # Tokens the organization may spend each calendar month, set by superusers only; empty for no limit
    monthly_token_budget = models.PositiveBigIntegerField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    FEATURES = ("property_questions", "inventory_questions", "efficiency_advice")

    def __str__(self):
        return f"Agent of {self.organization_id}"

    def features(self) -> dict[str, bool]:
        return {feature: getattr(self, feature) for feature in self.FEATURES}

    @classmethod
    def for_organization(cls, organization) -> "OrganizationAgent":
        """The organization's agent, created blank if the organization predates agents"""
        agent, _ = cls.objects.get_or_create(organization=organization)
        return agent

    @classmethod
    def is_available(cls, organization) -> bool:
        """Whether the organization's agent can be used: on for the server, and switched off by neither owner nor superuser"""
        return settings.SEED_AGENT_ENABLED and cls.for_organization(organization).is_on

    @property
    def is_on(self) -> bool:
        return self.enabled and not self.admin_disabled


class AgentKnowledgeSource(models.Model):
    """
    A body of reference text (the TKBL measure catalog, or a technical reference manual (TRM)) that an organization's
    agent can read. Always belongs to one organization: each organization that adds a default source gets its own copy (whose
    passages are copied from another organization's copy of the same version, since a default is the server's public text).
    """

    TKBL = 1
    TRM = 2
    OTHER = 3
    KINDS = ((TKBL, "TKBL"), (TRM, "TRM"), (OTHER, "Other"))
    # What the upload endpoint calls each kind
    KIND_NAMES = {"trm": TRM, "other": OTHER}

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="agent_knowledge_sources")
    name = models.CharField(max_length=255)
    kind = models.IntegerField(choices=KINDS, default=OTHER)
    # Set when the source is one of the defaults (see seed.agent.knowledge.DEFAULTS), which an organization adds once
    default_key = models.CharField(max_length=100, blank=True, default="")
    # The version of the default its passages were read from, so a copy is only reused while the server's default is unchanged
    default_version = models.CharField(max_length=64, blank=True, default="")
    file = models.FileField(upload_to=knowledge_upload_path, max_length=500, null=True, blank=True)
    filename = models.CharField(max_length=255, blank=True, default="")
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    indexed_at = models.DateTimeField(null=True, blank=True)
    index_requested_at = models.DateTimeField(null=True, blank=True)
    index_error = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        ordering = ["-created", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "default_key"], condition=~Q(default_key=""), name="agent_knowledge_source_unique_default"
            )
        ]

    def __str__(self):
        return f"Agent knowledge {self.pk}: {self.name}"


class AgentKnowledgeChunk(AgentChunk):
    """A passage of a knowledge source, read only through its source's organization (`source__organization`)"""

    source = models.ForeignKey(AgentKnowledgeSource, on_delete=models.CASCADE, related_name="chunks")
    # What the passage is about (a measure name, a section), shown with its source when cited
    title = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["source_id", "seq"]
        constraints = [models.UniqueConstraint(fields=["source", "seq"], name="agent_knowledge_chunk_unique_seq")]
        indexes = [GinIndex(fields=["search_vector"], name="agent_knowledge_chunk_search")]


class AgentUsage(models.Model):
    """
    The tokens one question to the SEED Agent (or the reading of one document) spent on the model server, for the organization
    it was asked in and the user who asked. Counts only: no question, answer or text is kept. Seen by superusers alone
    (see seed.agent.usage.token_usage).
    """

    PROPERTY_QUESTION = "property_question"
    INVENTORY_QUESTION = "inventory_question"
    ADVICE = "advice"
    INDEXING = "indexing"
    FEATURES = (
        (PROPERTY_QUESTION, "Property question"),
        (INVENTORY_QUESTION, "Inventory question"),
        (ADVICE, "Efficiency measures"),
        (INDEXING, "Reading documents"),
    )

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="agent_usage")
    # Empty for work no user started (reading an uploaded document), and for users who were deleted
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    feature = models.CharField(max_length=30, choices=FEATURES)
    created = models.DateTimeField(auto_now_add=True)
    chat_model = models.CharField(max_length=255, blank=True, default="")
    chat_calls = models.PositiveIntegerField(default=0)
    prompt_tokens = models.PositiveBigIntegerField(default=0)
    completion_tokens = models.PositiveBigIntegerField(default=0)
    embedding_model = models.CharField(max_length=255, blank=True, default="")
    embedding_calls = models.PositiveIntegerField(default=0)
    embedding_tokens = models.PositiveBigIntegerField(default=0)
    # Calls whose tokens were estimated from the text's length, because the model server did not report them
    estimated_calls = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created", "-id"]
        indexes = [
            models.Index(fields=["organization", "created"], name="agent_usage_org_created"),
            models.Index(fields=["user", "created"], name="agent_usage_user_created"),
        ]

    def __str__(self):
        return f"Agent usage {self.pk}: organization {self.organization_id}"


@receiver(post_save, sender=Organization)
def create_blank_agent(sender, instance, created, **kwargs):
    """Every new organization gets an agent, which knows nothing until its owner adds knowledge"""
    if created:
        OrganizationAgent.objects.get_or_create(organization=instance)


@receiver(post_delete, sender=AgentKnowledgeSource)
def delete_source_file(sender, instance, **kwargs):
    """Remove an uploaded file with its source, also when the rows go because their organization is deleted"""
    if instance.file:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))
