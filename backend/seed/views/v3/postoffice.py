"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.forms.models import model_to_dict
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema, extend_schema_view
from post_office import mail
from rest_framework.exceptions import ValidationError

from seed.lib.superperms.orgs.decorators import has_perm
from seed.models import PostOfficeEmail, PostOfficeEmailTemplate, PropertyState
from seed.serializers.postoffice import PostOfficeEmailSerializer, PostOfficeSerializer
from seed.utils.api_schema import AutoSchemaHelper, extend_schema_org_query_param
from seed.utils.user_templates import fill_placeholders, validate_placeholders
from seed.utils.viewsets import SEEDOrgModelViewSet


@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="list",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="retrieve",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="update",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="destroy",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="create",
)
@extend_schema_org_query_param
class PostOfficeViewSet(SEEDOrgModelViewSet):
    """Email templates of an organization"""

    model = PostOfficeEmailTemplate
    serializer_class = PostOfficeSerializer
    pagination_class = None

    def get_queryset(self):
        return PostOfficeEmailTemplate.objects.filter(organization_id=self.get_organization(self.request)).order_by("name")

    def perform_create(self, serializer):
        org_id = self.get_organization(self.request)
        user = self.request.user
        serializer.save(organization_id=org_id, user=user)


@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="list",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="retrieve",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="destroy",
)
@method_decorator(
    [
        has_perm("requires_owner"),
    ],
    name="create",
)
@extend_schema_org_query_param
@extend_schema_view(
    create=extend_schema(
        description="Send the template's email to the owner of each property state, recording each sent email. "
        "Responds with the last recorded email.",
        request=AutoSchemaHelper.json_body(
            {"from_email": "string", "template_id": "integer", "inventory_id": ["integer"], "inventory_type": "string"},
            required=["from_email", "template_id"],
            description="""
                - from_email: required by validation, but replaced by the server's email address
                - template_id: ID of the email template to send
                - inventory_id: IDs of the property states whose owners are emailed
                - inventory_type: "properties" (tax lots have no owner email)
            """,
        ),
    ),
)
class PostOfficeEmailViewSet(SEEDOrgModelViewSet):
    """Emails sent from an organization's email templates"""

    model = PostOfficeEmail
    serializer_class = PostOfficeEmailSerializer
    pagination_class = None
    # Sent emails are a record. Changing one and queueing it again would send it with, e.g., another From header
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return PostOfficeEmail.objects.filter(organization_id=self.get_organization(self.request))

    def perform_create(self, serializer):
        template_id = self.request.data.get("template_id")
        inventory_id = self.request.data.get("inventory_id", [])
        if self.request.data.get("inventory_type") != "properties":
            raise ValidationError({"inventory_type": ["Emails can only be sent to property owners: tax lots have no owner email."]})

        org_id = self.get_organization(self.request)
        properties = PropertyState.objects.filter(id__in=inventory_id, propertyview__property__organization_id=org_id)
        if not properties:
            return
        template = PostOfficeEmailTemplate.objects.filter(id=template_id, organization_id=org_id).first()
        if template is None:
            raise ValidationError({"template_id": ["No such email template."]})

        # Owners write the templates, so they may only have {{ field_name }} placeholders, which SEED fills in itself
        try:
            for source in (template.subject, template.content, template.html_content):
                validate_placeholders(source)
        except DjangoValidationError as e:
            raise ValidationError({"template_id": e.messages}) from e
        subject_length = PostOfficeEmail._meta.get_field("subject").max_length
        many_to_many = [field.name for field in PropertyState._meta.many_to_many]

        # A template that can't be filled in for one of the records sends none: the queued emails are rolled back
        with transaction.atomic():
            for prop in properties:
                # The record's fields and extra data columns, which the fields win over. Many-to-many fields (e.g.,
                # measures) are left out: they're model instances, not data
                values = {**(prop.extra_data or {}), **model_to_dict(prop, exclude=many_to_many)}
                try:
                    # a header can't have line breaks
                    subject = " ".join(fill_placeholders(template.subject, values).split())
                    message = fill_placeholders(template.content, values)
                    html_message = fill_placeholders(template.html_content, values, html=True)
                except DjangoValidationError as e:
                    raise ValidationError({"template_id": e.messages}) from e
                if len(subject) > subject_length:
                    raise ValidationError({"template_id": ["The email's subject would be too long."]})

                ptr = mail.send(
                    prop.owner_email,
                    settings.SERVER_EMAIL,
                    subject=subject,
                    message=message,
                    html_message=html_message,
                    backend="post_office_backend",
                )

                user = self.request.user

                # Assigning all the fields inside of postoffice to seed_postoffice
                email_data = {
                    "email_ptr_id": ptr.id,
                    "from_email": settings.SERVER_EMAIL,
                    "to": ptr.to,
                    "cc": ptr.cc,
                    "bcc": ptr.bcc,
                    "subject": ptr.subject,
                    "message": ptr.message,
                    "html_message": ptr.html_message,
                    "status": ptr.status,
                    "priority": ptr.priority,
                    "created": ptr.created,
                    "last_updated": ptr.last_updated,
                    "scheduled_time": ptr.scheduled_time,
                    "headers": ptr.headers,
                    "context": ptr.context,
                    "template_id": template.id,
                    "backend_alias": ptr.backend_alias,
                    "number_of_retries": ptr.number_of_retries,
                    "expires_at": ptr.expires_at,
                }

                # record each email separately, rather than updating (and overwriting the email of) the previously saved record
                serializer.instance = None
                serializer.save(**email_data, organization_id=org_id, user=user)
