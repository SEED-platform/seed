"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.utils.translation import gettext_lazy as _
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework import serializers

from seed.landing.models import SEEDUser as User
from seed.utils.two_factor import get_two_factor_device
from seed.views.main import _get_default_org as get_default_org_for_user


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "username", "api_key", "is_superuser", "id", "pk", "color_scheme")

    def to_representation(self, instance):
        ret = super().to_representation(instance)

        two_factor_device = get_two_factor_device(instance)
        if isinstance(two_factor_device, EmailDevice):
            ret["two_factor_method"] = "email"
        elif isinstance(two_factor_device, TOTPDevice):
            ret["two_factor_method"] = "token"
        else:
            ret["two_factor_method"] = "disabled"

        additional_fields = dict(
            list(
                zip(
                    ("org_id", "org_name", "org_role", "ali_name", "ali_id", "is_ali_root", "is_ali_leaf", "org_user_id", "settings"),
                    get_default_org_for_user(instance),
                    strict=False,
                )
            )
        )
        for k, v in additional_fields.items():
            ret[k] = v

        return ret


class UserColorSchemeSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("color_scheme",)
        extra_kwargs = {"color_scheme": {"required": True}}


class UserUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        extra_kwargs = {
            "first_name": {"required": True},
            "last_name": {"required": True},
            "email": {"required": True, "allow_blank": False},
        }


class UserCreateSerializer(UserUpdateSerializer):
    # Existing accounts can have addresses that EmailValidator rejects, e.g., with single-label domains
    email = serializers.CharField(label=_("email address").capitalize(), max_length=254)

    def validate_email(self, value):
        if not User.objects.filter(username=value.lower()).exists():
            try:
                validate_email(value)
            except DjangoValidationError as e:
                raise serializers.ValidationError(e.messages) from e
        return value
