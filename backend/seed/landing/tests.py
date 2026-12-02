"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from seed.landing.models import SEEDUser as User
from seed.landing.urls import ACCOUNT_LINK_PARAMS
from seed.landing.views import activate


class AccountActivationTest(TestCase):
    def test_activation_route_pattern_matches_real_tokens(self):
        user = User.objects.create_user(username="new_user@demo.com", email="new_user@demo.com")
        link = f"{urlsafe_base64_encode(force_bytes(user.pk))}/{default_token_generator.make_token(user)}"

        self.assertRegex(link, rf"^{ACCOUNT_LINK_PARAMS}$")

    def test_invalid_activation_link_shows_an_error_page(self):
        # The activation route only exists when self-registration is enabled, so call the view directly
        request = RequestFactory().get("/activate/")
        request.user = AnonymousUser()
        request.session = self.client.session

        response = activate(request, "MQ", "invalid-token")

        self.assertEqual(response.status_code, 200)


class UserLoginTest(TestCase):
    def setUp(self):
        self.user_details = {"username": "test_user@demo.com", "email": "test_user@demo.com", "password": "test_password"}
        self.user = User.objects.create_user(**self.user_details)
        self.login_url = reverse("landing:login")

    def test_simple_login(self):
        """
        Happy path login
        """
        response = self.client.post(self.login_url, self.user_details, secure=True)
        self.assertTrue(response.status_code == 302)
        self.assertTrue(response.url == "/account/login/")

    def test_two_factor_login_template_has_expected_username_field(self):
        response = self.client.get(reverse("login"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="id_auth-username"')
        self.assertNotContains(response, 'name="username"')

    def test_failed_login_does_not_reveal_the_account_or_allow_resending_its_token(self):
        email_2fa = {"username": "email_2fa@demo.com", "email": "email_2fa@demo.com", "password": "test_password"}
        EmailDevice.objects.create(user=User.objects.create_user(**email_2fa), name="default")
        totp_2fa = {"username": "totp_2fa@demo.com", "email": "totp_2fa@demo.com", "password": "test_password"}
        TOTPDevice.objects.create(user=User.objects.create_user(**totp_2fa), name="default")

        outcomes = []
        for username in (self.user_details["username"], email_2fa["username"], totp_2fa["username"], "nobody@demo.com"):
            client = Client()
            auth = {"custom_login_view-current_step": "auth", "auth-username": username, "auth-password": "wrong_password"}
            response = client.post(reverse("login"), auth, secure=True)
            resend = client.post(reverse("login"), {"custom_login_view-current_step": "auth", "resend_email": "1"}, secure=True)
            outcomes.append((response.status_code, resend.status_code, "user_email" in client.session))

        # Existing accounts, with and without 2FA, get the same responses as unknown usernames
        self.assertEqual(outcomes, [(200, 200, False)] * 4)
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(User.objects.get(pk=self.user.pk).prompt_2fa)

    def test_resend_email_token_reaches_users_with_uppercase_emails(self):
        # Usernames are lowercase, but emails keep their case
        details = {"username": "upper_case@demo.com", "email": "Upper_Case@demo.com", "password": "test_password"}
        EmailDevice.objects.create(user=User.objects.create_user(**details), name="default")
        auth = {"custom_login_view-current_step": "auth", "auth-username": details["username"], "auth-password": details["password"]}
        self.client.post(reverse("login"), auth, secure=True)
        sent = len(mail.outbox)  # the token step sends the first token

        self.client.post(reverse("login"), {"custom_login_view-current_step": "token", "resend_email": "1"}, secure=True)

        self.assertEqual(len(mail.outbox), sent + 1)

    def test_two_factor_login_state_is_per_browser(self):
        """Concurrent two factor logins must not see each other's email (it used to be stored in the shared cache)"""
        users = []
        for name in ("user_a", "user_b"):
            details = {"username": f"{name}@demo.com", "email": f"{name}@demo.com", "password": "test_password"}
            EmailDevice.objects.create(user=User.objects.create_user(**details), name="default")
            users.append(details)

        login_url = reverse("login")
        clients = [Client(), Client()]
        for client, details in zip(clients, users, strict=True):
            response = client.post(
                login_url,
                {"custom_login_view-current_step": "auth", "auth-username": details["username"], "auth-password": details["password"]},
                secure=True,
            )
            self.assertEqual(response.status_code, 200)

        for client, details in zip(clients, users, strict=True):
            self.assertEqual(client.session["user_email"], details["email"])
            self.assertEqual(client.session["method_2fa"], "email")

        # the first browser's token step still offers to resend the token to its own user
        response = clients[0].post(login_url, {"custom_login_view-current_step": "token", "token-otp_token": "000000"}, secure=True)
        self.assertContains(response, f'Resend Email Token to "{users[0]["email"]}"')
        self.assertNotContains(response, users[1]["email"])
