"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import base64
import binascii

import pyotp
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django_otp import devices_for_user
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.decorators import has_perm
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.two_factor import generate_qr_code

optional_org_id_field = AutoSchemaHelper.query_org_id_field(
    required=False, description="Organization ID (defaults to the user's default organization)"
)
user_email_body = AutoSchemaHelper.json_body(
    {"user_email": "string"}, required=["user_email"], description="`user_email` must be the current user's email"
)


class TwoFactorViewSet(viewsets.ViewSet, OrgMixin):
    @extend_schema(
        parameters=[AutoSchemaHelper.query_org_id_field()],
        request=AutoSchemaHelper.json_body(
            {
                "user_email": "string",
                "methods": {
                    "disabled": "boolean",
                    "email": "boolean",
                    "token": "boolean",
                },
            },
            required=["user_email", "methods"],
            description="`user_email` must be the current user's email. Exactly one of `methods` must be true",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"methods": {"disabled": "boolean", "email": "boolean", "token": "boolean"}, "qr_code": "string"},
                description="The user's resulting methods. `qr_code` (a base64 PNG) is only included when enabling the token method",
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
            has_perm("can_modify_data"),
        ]
    )
    @action(detail=False, methods=["POST"])
    def set_method(self, request):
        """
        Sets the 2 Factor Authentication method for the current user. The options are 'disabled', 'email', or 'token'.
        If any organization associated with the user requires 2 Factor Authentication the 'disabled' option will be disabled.
        If 'email' is set a test email will be sent to the user
        If 'token' is set a QR code will be presented to the user for verification before setting the method
        """
        org_id = self.get_organization(request)
        user_email = request.data.get("user_email")
        methods = request.data.get("methods")
        if not org_id or not user_email or not methods:
            return JsonResponse({"status": "error", "message": "Missing Arguments, request must user_email, and methods"})

        if len([value for value in methods.values() if value]) != 1:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "methods attribute must only have one 'true' key. Ex: methods: {'disabled': true, 'email': false, 'token': false}",
                }
            )

        user, error = get_user(request, user_email, org_id)
        if error:
            return error

        require_2fa = bool(user.orgs.filter(require_2fa=True))
        if methods.get("disabled") and require_2fa:
            return JsonResponse({"status": "error", "message": "2 Factor Authentication is required for your organization"})

        devices = list(devices_for_user(user))
        email_active = bool(devices and isinstance(devices[0], EmailDevice))
        token_active = bool(devices and isinstance(devices[0], TOTPDevice))
        qr_code_img = None

        # token_active = type(devices[0]) == Token?
        if methods.get("email") is True and not email_active:
            email_device = EmailDevice.objects.create(user=user, name="default")
            if email_device:
                [device.delete() for device in devices]
                # just for user confirmation
                email_device.generate_challenge()

        elif methods.get("token") is True and not token_active:
            # generate qr code
            secret_key = pyotp.random_base32()
            request.session["otp_secret_key"] = secret_key

            issuer_name = "SEED-Platform"
            otp_url = f"otpauth://totp/{issuer_name}:{user_email}?secret={secret_key}&issuer={issuer_name}"
            qr_code_img = generate_qr_code(otp_url)

        elif methods.get("disabled"):
            [device.delete() for device in devices]
        else:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "methods attribute must only have one 'true' key. Ex: methods: {'disabled': true, 'email': false, 'token': false}",
                }
            )

        devices = list(devices_for_user(user))

        response = {
            "methods": {
                "disabled": bool(not devices),
                "email": bool(devices and isinstance(devices[0], EmailDevice)),
                "token": bool(devices and isinstance(devices[0], TOTPDevice)),
            }
        }
        if qr_code_img:
            response["qr_code"] = qr_code_img

        return JsonResponse(response)

    @extend_schema(
        parameters=[optional_org_id_field],
        request=user_email_body,
        responses={200: AutoSchemaHelper.schema_factory({"message": "string"})},
    )
    @method_decorator(
        [
            api_endpoint,
        ]
    )
    @action(detail=False, methods=["POST"])
    def resend_token_email(self, request):
        """
        Resends the token email to the user
        """
        org_id = self.get_organization(request)
        user_email = request.data.get("user_email")
        user, error = get_user(request, user_email, org_id)
        if error:
            return error

        devices = list(devices_for_user(user))
        device = devices[0] if devices else None
        if not device or not isinstance(device, EmailDevice):
            return JsonResponse({"message": "Email two factor authentication not configured"})

        # django-otp waits for a cooldown between emails
        if not device.generate_is_allowed()[0]:
            return JsonResponse({"message": "A token email was just sent. Try again in a minute"}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        device.generate_challenge()
        return JsonResponse({"message": "Token email sent"})

    @extend_schema(
        parameters=[optional_org_id_field],
        request=user_email_body,
        responses={200: AutoSchemaHelper.schema_factory({"qr_code": "string"}, description="`qr_code` is a base64 PNG")},
    )
    @method_decorator(
        [
            api_endpoint,
        ]
    )
    @action(detail=False, methods=["POST"])
    def generate_qr_code(self, request):
        """
        Generates a QR code to be verified before setting the 2 factor method.
        """
        org_id = self.get_organization(request)
        user_email = request.data.get("user_email")
        _, error = get_user(request, user_email, org_id)
        if error:
            return error

        secret_key = pyotp.random_base32()
        request.session["otp_secret_key"] = secret_key

        issuer_name = "SEED-Platform"
        otp_url = f"otpauth://totp/{issuer_name}:{user_email}?secret={secret_key}&issuer={issuer_name}"
        qr_code_img = generate_qr_code(otp_url)

        return JsonResponse({"qr_code": qr_code_img})

    @extend_schema(
        parameters=[optional_org_id_field],
        request=AutoSchemaHelper.json_body(
            {"user_email": "string", "code": "string"},
            required=["user_email", "code"],
            description="`user_email` must be the current user's email. `code` is the authenticator app code",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"success": "boolean", "error": "string", "message": "string"},
                description="`success` is true if the code was verified, otherwise `error` or `message` describes the failure",
            )
        },
    )
    @method_decorator(
        [
            api_endpoint,
        ]
    )
    @action(detail=False, methods=["POST"])
    def verify_code(self, request):
        """
        Verifies an authenticator app code. A session secret key is required to validate the device
        """
        org_id = self.get_organization(request)
        secret_key = request.session.get("otp_secret_key")
        if not secret_key:
            return JsonResponse({"message": "Invalid request. Missing secret key"})

        # secret key needs to be converted to hex
        key_bytes = base64.b32decode(secret_key, casefold=True)
        hex_key = binascii.hexlify(key_bytes).decode("utf-8")

        user_email = request.data.get("user_email")
        code = request.data.get("code")
        user, error = get_user(request, user_email, org_id)
        if error:
            return error

        totp = pyotp.TOTP(secret_key)
        device = None
        if totp.verify(code):
            devices = list(devices_for_user(user))
            device = TOTPDevice.objects.create(user=user, name="default", confirmed=True, key=hex_key)
            if device:
                [device.delete() for device in devices]

                return JsonResponse({"success": True})
            return JsonResponse({"error": "Code not verified."})
        else:
            return JsonResponse({"error": "Code not verified."})


def get_user(request, user_email, org_id):
    """Users can only manage their own two factor authentication"""
    try:
        user = User.objects.get(pk=request.user.pk, email=user_email, orgs=org_id)
        return user, None
    except User.DoesNotExist:
        return None, JsonResponse({"status": "error", "message": "No such resource."})
