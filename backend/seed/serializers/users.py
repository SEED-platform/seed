"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django_otp import devices_for_user
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework import serializers

from seed.landing.models import SEEDUser as User
from seed.views.main import _get_default_org as get_default_org_for_user


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "username", "api_key", "is_superuser", "id", "pk", "color_scheme")

    def to_representation(self, instance):
        ret = super().to_representation(instance)

        two_factor_devices = list(devices_for_user(instance))
        if two_factor_devices and isinstance(two_factor_devices[0], EmailDevice):
            ret["two_factor_method"] = "email"
        elif two_factor_devices and isinstance(two_factor_devices[0], TOTPDevice):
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
