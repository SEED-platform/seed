"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from rest_framework import serializers

from seed.models import PostOfficeEmail as Email
from seed.models import PostOfficeEmailTemplate as EmailTemplate
from seed.utils.user_templates import validate_placeholders


class PostOfficeSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailTemplate
        fields = (
            "id",
            "name",
            "description",
            "subject",
            "content",
            "html_content",
            "created",
            "last_updated",
            "default_template_id",
            "language",
        )
        # Only {{ field_name }} placeholders, which SEED fills in when sending (replacing post_office's Django syntax check)
        extra_kwargs = {
            "user": {"read_only": True},
            "organization": {"read_only": True},
            "subject": {"validators": [validate_placeholders]},
            "content": {"validators": [validate_placeholders]},
            "html_content": {"validators": [validate_placeholders]},
        }


class PostOfficeEmailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Email
        fields = (
            "id",
            "from_email",
            "to",
            "cc",
            "bcc",
            "subject",
            "message",
            "html_message",
            "status",
            "priority",
            "created",
            "last_updated",
            "scheduled_time",
            "headers",
            "context",
            "template_id",
            "backend_alias",
            "number_of_retries",
            "expires_at",
        )
        # post_office renders an email's template again when it's delivered if the email has a context, so SEED sends
        # emails without one, already rendered
        extra_kwargs = {"user": {"read_only": True}, "organization": {"read_only": True}, "context": {"read_only": True}}
