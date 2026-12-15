"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
from datetime import timedelta

import pyotp
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from seed.tests.util import AccessLevelBaseTestCase

NO_SUCH_RESOURCE = {"status": "error", "message": "No such resource."}
DISABLED = {"disabled": True, "email": False, "token": False}


class TwoFactorViewsTests(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.child_member_user.email = "child_member@demo.com"
        self.child_member_user.save()
        self.owner_device = EmailDevice.objects.create(user=self.root_owner_user, name="default")

    def _post(self, url_name, data):
        return self.client.post(
            reverse(f"api:v3:two_factor-{url_name}") + f"?organization_id={self.org.id}",
            data=json.dumps(data),
            content_type="application/json",
        )

    def test_set_method_for_self(self):
        self.login_as_root_owner()
        response = self._post("set-method", {"user_email": self.root_owner_user.email, "methods": DISABLED})

        self.assertEqual(response.json(), {"methods": DISABLED})
        self.assertFalse(EmailDevice.objects.filter(user=self.root_owner_user).exists())

    def test_backup_tokens_do_not_hide_the_method(self):
        StaticDevice.objects.create(user=self.root_owner_user, name="backup")
        self.login_as_root_owner()

        self.assertEqual(self.client.get(reverse("api:v3:user-current")).json()["two_factor_method"], "email")
        response = self._post("resend-token-email", {"user_email": self.root_owner_user.email})
        self.assertEqual(response.json(), {"message": "Token email sent"})

        # Choosing the current method again keeps the devices
        email = {"disabled": False, "email": True, "token": False}
        self._post("set-method", {"user_email": self.root_owner_user.email, "methods": email})
        self.assertEqual(list(EmailDevice.objects.filter(user=self.root_owner_user)), [self.owner_device])
        self.assertTrue(StaticDevice.objects.filter(user=self.root_owner_user).exists())
        # Choosing an authenticator app changes nothing until its first code is verified
        token = {"disabled": False, "email": False, "token": True}
        response = self._post("set-method", {"user_email": self.root_owner_user.email, "methods": token})
        self.assertEqual(response.json()["methods"], email)

    def test_set_method_for_another_user_is_denied(self):
        self.login_as_child_member()
        response = self._post("set-method", {"user_email": self.root_owner_user.email, "methods": DISABLED})

        self.assertEqual(response.json(), NO_SUCH_RESOURCE)
        self.assertTrue(EmailDevice.objects.filter(pk=self.owner_device.pk).exists())

    def test_token_device_for_another_user_is_denied(self):
        self.login_as_child_member()
        response = self._post("generate-qr-code", {"user_email": self.root_owner_user.email})
        self.assertEqual(response.json(), NO_SUCH_RESOURCE)

        # a secret key generated for the requester cannot be used to set another user's device
        response = self._post("generate-qr-code", {"user_email": self.child_member_user.email})
        self.assertIn("qr_code", response.json())
        totp = pyotp.TOTP(self.client.session["otp_secret_key"])

        response = self._post("verify-code", {"user_email": self.root_owner_user.email, "code": totp.now()})
        self.assertEqual(response.json(), NO_SUCH_RESOURCE)
        self.assertFalse(TOTPDevice.objects.filter(user=self.root_owner_user).exists())
        self.assertTrue(EmailDevice.objects.filter(pk=self.owner_device.pk).exists())

        response = self._post("verify-code", {"user_email": self.child_member_user.email, "code": totp.now()})
        self.assertEqual(response.json(), {"success": True})
        self.assertTrue(TOTPDevice.objects.filter(user=self.child_member_user).exists())

    def test_resend_token_email_for_another_user_is_denied(self):
        self.login_as_child_member()
        response = self._post("resend-token-email", {"user_email": self.root_owner_user.email})

        self.assertEqual(response.json(), NO_SUCH_RESOURCE)

    def test_resend_token_email_without_device(self):
        self.login_as_child_member()
        response = self._post("resend-token-email", {"user_email": self.child_member_user.email})
        self.assertEqual(response.json(), {"message": "Email two factor authentication not configured"})

        self.login_as_root_owner()
        response = self._post("resend-token-email", {"user_email": self.root_owner_user.email})
        self.assertEqual(response.json(), {"message": "Token email sent"})

    def test_resend_token_email_waits_for_the_cooldown(self):
        self.login_as_root_owner()
        responses = [self._post("resend-token-email", {"user_email": self.root_owner_user.email}) for _ in range(2)]

        self.assertEqual([response.status_code for response in responses], [200, 429])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Your Token for SEED-Platform login is: ", mail.outbox[0].body)

    def test_verify_code_without_secret_key(self):
        self.login_as_child_member()
        response = self._post("verify-code", {"user_email": self.child_member_user.email, "code": "123456"})

        self.assertEqual(response.json(), {"message": "Invalid request. Missing secret key"})
        self.assertFalse(TOTPDevice.objects.filter(user=self.child_member_user).exists())

    # Without a cooldown between emails, since this sends two right away
    @override_settings(OTP_EMAIL_TOKEN_VALIDITY=1800, OTP_EMAIL_COOLDOWN_DURATION=0)
    def test_emailed_token_uses_configured_validity(self):
        min_valid_until = timezone.now() + timedelta(seconds=1700)

        # resending the token from the account security page
        self.login_as_root_owner()
        response = self._post("resend-token-email", {"user_email": self.root_owner_user.email})
        self.assertEqual(response.json(), {"message": "Token email sent"})
        self.owner_device.refresh_from_db()
        self.assertGreater(self.owner_device.valid_until, min_valid_until)

        # the token emailed by the JWT login flow
        self.owner_device.valid_until = timezone.now()
        self.owner_device.save()
        self.client.logout()
        response = self.client.post(
            reverse("token_obtain_pair"),
            data={"username": self.root_owner_user_details["username"], "password": self.root_owner_user_details["password"]},
        )
        self.assertEqual(response.json(), {"two_factor_required": True, "two_factor_method": "email"})
        self.owner_device.refresh_from_db()
        self.assertGreater(self.owner_device.valid_until, min_valid_until)
