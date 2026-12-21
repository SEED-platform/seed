"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from base64 import b32encode

import pyotp
import pytest
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from seed.landing.models import SEEDUser as User
from seed.landing.throttling import get_client_ip
from seed.landing.ui_preference import UI_COOKIE
from seed.landing.urls import ACCOUNT_LINK_PARAMS
from seed.landing.views import activate


class AccountActivationTest(TestCase):
    def test_activation_route_pattern_matches_real_tokens(self):
        user = User.objects.create_user(username="new_user@demo.com", email="new_user@demo.com")
        link = f"{urlsafe_base64_encode(force_bytes(user.pk))}/{default_token_generator.make_token(user)}"

        self.assertRegex(link, rf"^{ACCOUNT_LINK_PARAMS}$")

    def test_valid_activation_link_activates(self):
        user = User.objects.create_user(username="new_user@demo.com", email="new_user@demo.com", is_active=False)
        # The activation route only exists when self-registration is enabled, so call the view directly
        request = RequestFactory().get("/activate/")
        request.user = AnonymousUser()
        request.session = self.client.session
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)

        response = activate(request, uid, token)

        self.assertEqual((response.status_code, response.url), (302, reverse("landing:landing_page")))
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(activate(request, uid, token).status_code, 200)  # the link only works once

        # The new UI has its own sign-in, so only the legacy UI's users are logged in to Django
        self.assertNotIn(SESSION_KEY, request.session)
        request.COOKIES[UI_COOKIE] = "legacy"
        activate(request, uid, default_token_generator.make_token(user))
        self.assertEqual(request.session[SESSION_KEY], str(user.pk))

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
        self.client.cookies[UI_COOKIE] = "legacy"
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

    @override_settings(OTP_EMAIL_COOLDOWN_DURATION=0)  # the auth step just sent a token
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


class BackupTokensTest(TestCase):
    """Backup tokens are an OTP device too, which must not replace the one that the user signs in with"""

    def setUp(self):
        self.credentials = {"username": "test_user@demo.com", "password": "test_password"}
        self.user = User.objects.create_user(email="test_user@demo.com", **self.credentials)
        self.backup_tokens = StaticDevice.objects.create(user=self.user, name="backup").token_set
        self.backup_tokens.create(token="abcd2345")

    def _token(self, **data):
        return self.client.post(reverse("token_obtain_pair"), {**self.credentials, **data})

    def test_authenticator_codes_sign_in(self):
        device = TOTPDevice.objects.create(user=self.user, name="default")
        code = pyotp.TOTP(b32encode(device.bin_key).decode()).now()

        self.assertEqual(self._token().json(), {"two_factor_required": True, "two_factor_method": "token"})
        self.assertIn("access", self._token(otp_token=f"{code[:3]} {code[3:]}").json())
        self.assertEqual(StaticDevice.objects.get(user=self.user).throttling_failure_count, 0)

    def test_emailed_codes_sign_in(self):
        device = EmailDevice.objects.create(user=self.user, name="default")

        self.assertEqual(self._token().json(), {"two_factor_required": True, "two_factor_method": "email"})
        self.assertEqual(len(mail.outbox), 1)
        device.refresh_from_db()
        self.assertIn("access", self._token(otp_token=device.token).json())

    def test_backup_tokens_sign_in_once(self):
        TOTPDevice.objects.create(user=self.user, name="default")

        self.backup_tokens.create(token="23456723")  # they are random, so a few have no letters

        for token in ("abcd2345", "23456723"):
            with self.subTest(token=token):
                self.assertIn("access", self._token(otp_token=token).json())
                self.assertNotIn("access", self._token(otp_token=token).json())
                StaticDevice.objects.update(throttling_failure_count=0)  # reusing it above was a failed attempt

    def test_wrong_codes_do_not_lock_the_backup_tokens(self):
        TOTPDevice.objects.create(user=self.user, name="default")

        self.assertEqual(self._token(otp_token="000000").status_code, 400)

        self.assertIn("access", self._token(otp_token="abcd2345").json())

    @override_settings(OTP_EMAIL_COOLDOWN_DURATION=0)  # the auth step just sent a code
    def test_the_login_form_resends_emailed_codes(self):
        EmailDevice.objects.create(user=self.user, name="default")
        auth = {"auth-username": self.credentials["username"], "auth-password": self.credentials["password"]}

        self.client.post(reverse("login"), {"custom_login_view-current_step": "auth", **auth}, secure=True)

        self.assertEqual(self.client.session["method_2fa"], "email")
        sent = len(mail.outbox)
        self.client.post(reverse("login"), {"custom_login_view-current_step": "token", "resend_email": "1"}, secure=True)
        self.assertEqual(len(mail.outbox), sent + 1)


LIMITED_RATES = {**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"login": "2/minute", "account_email": "1/hour"}}


@override_settings(REST_FRAMEWORK=LIMITED_RATES)
class RateLimitTest(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user_details = {"username": "test_user@demo.com", "email": "test_user@demo.com", "password": "test_password"}
        self.user = User.objects.create_user(**self.user_details)

    def test_login_form_posts_are_rate_limited(self):
        data = {"custom_login_view-current_step": "auth", "auth-username": "nobody@demo.com", "auth-password": "wrong"}

        responses = [self.client.post(reverse("login"), data, secure=True) for _ in range(3)]

        self.assertEqual([response.status_code for response in responses], [200, 200, 429])
        self.assertIn("Retry-After", responses[2])
        self.assertEqual(self.client.get(reverse("login"), secure=True).status_code, 200)

    def test_token_endpoint_is_rate_limited(self):
        data = {"username": "nobody@demo.com", "password": "wrong"}

        statuses = [self.client.post(reverse("token_obtain_pair"), data).status_code for _ in range(3)]

        self.assertEqual(statuses, [401, 401, 429])

    def test_rate_limits_apply_to_logged_in_users_too(self):
        self.client.force_login(self.user)

        statuses = [self.client.post(reverse("landing:password_reset"), {"email": self.user.email}).status_code for _ in range(2)]

        self.assertEqual(statuses, [302, 429])

    def test_password_reset_emails_are_rate_limited(self):
        data = {"email": self.user.email}

        statuses = [self.client.post(reverse("landing:password_reset"), data).status_code for _ in range(2)]

        self.assertEqual(statuses, [302, 429])

    @override_settings(REST_FRAMEWORK={**LIMITED_RATES, "NUM_PROXIES": 1})
    def test_rate_limits_count_the_address_the_proxy_saw(self):
        data = {"username": "nobody@demo.com", "password": "wrong"}

        def post(forwarded_for):
            return self.client.post(reverse("token_obtain_pair"), data, HTTP_X_FORWARDED_FOR=forwarded_for).status_code

        # Spoofed entries before the proxy's don't create new buckets, while another client gets its own
        self.assertEqual([post("1.1.1.1, 10.0.0.1"), post("2.2.2.2, 10.0.0.1"), post("3.3.3.3, 10.0.0.1")], [401, 401, 429])
        self.assertEqual(post("10.0.0.2"), 401)


@override_settings(AXES_ENABLED=True, AXES_FAILURE_LIMIT=2)
class LoginLockoutTest(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user_details = {"username": "test_user@demo.com", "email": "test_user@demo.com", "password": "test_password"}
        User.objects.create_user(**self.user_details)

    def _form_login(self, password, **extra):
        data = {"custom_login_view-current_step": "auth", "auth-username": self.user_details["username"], "auth-password": password}
        return Client().post(reverse("login"), data, secure=True, **extra)

    def _token_login(self, password, **extra):
        data = {"username": self.user_details["username"], "password": password}
        return Client().post(reverse("token_obtain_pair"), data, **extra)

    def test_login_form_locks_out_repeated_failures_for_the_username_and_ip(self):
        self._form_login("wrong")
        self._form_login("wrong")

        locked_out = self._form_login(self.user_details["password"])
        other_ip = self._form_login(self.user_details["password"], REMOTE_ADDR="10.0.0.2")

        self.assertEqual(locked_out.status_code, 429)
        self.assertTemplateUsed(locked_out, "landing/too_many_requests.html")
        self.assertEqual(other_ip.status_code, 302)

    def test_token_endpoint_locks_out_repeated_failures_for_the_username_and_ip(self):
        self.assertEqual(self._token_login("wrong").status_code, 401)
        self.assertEqual(self._token_login("wrong").status_code, 429)

        locked_out = self._token_login(self.user_details["password"])
        other_ip = self._token_login(self.user_details["password"], REMOTE_ADDR="10.0.0.2")

        self.assertEqual(locked_out.status_code, 429)
        self.assertTrue(locked_out.json()["detail"].startswith("Too many failed login attempts."))
        self.assertIn("Retry-After", locked_out)
        self.assertEqual(other_ip.status_code, 200)
        self.assertIn("access", other_ip.json())

    def test_token_endpoint_logins_clear_earlier_failures(self):
        self._token_login("wrong")
        self.assertEqual(self._token_login(self.user_details["password"]).status_code, 200)

        # Without the reset, this would be the second failure, and lock the user out
        self.assertEqual(self._token_login("wrong").status_code, 401)
        self.assertEqual(self._token_login(self.user_details["password"]).status_code, 200)


class ClientIpTest(TestCase):
    def test_client_ip_groups_ipv6_addresses_by_network(self):
        def client_ip(address):
            return get_client_ip(RequestFactory().get("/", REMOTE_ADDR=address))

        self.assertEqual(client_ip("203.0.113.5"), "203.0.113.5")
        self.assertEqual(client_ip("::ffff:203.0.113.5"), "203.0.113.5")
        self.assertEqual(client_ip("2001:db8:1:2::1"), client_ip("2001:db8:1:2:ffff::2"))
        self.assertNotEqual(client_ip("2001:db8:1:2::1"), client_ip("2001:db8:1:3::1"))


class PasswordChangeRoutesTest(TestCase):
    def test_django_password_change_views_are_not_routed(self):
        """They rendered admin templates that fail outside DEBUG; users change their password with the users API instead"""
        for path in ("/password_change/", "/password_change/done/"):
            with self.subTest(path=path), pytest.raises(Resolver404):
                resolve(path)
        with pytest.raises(NoReverseMatch):
            reverse("landing:password_change")
