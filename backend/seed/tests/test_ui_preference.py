"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import tempfile
from urllib.parse import urlencode

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from seed.landing.models import SEEDUser as User
from seed.landing.ui_preference import UI_COOKIE


class UIPreferenceTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="test_user@demo.com", email="test_user@demo.com", password="test_password")

    def assert_opens(self, path, url):
        self.assertRedirects(self.client.get(path), url, fetch_redirect_response=False)

    def switch_ui(self, ui):
        return self.client.get(reverse("landing:switch_ui", args=[ui]))

    def test_new_ui_is_the_default(self):
        for path in (reverse("landing:landing_page"), reverse("landing:login")):
            self.assert_opens(path, "/ng-app/")

        # Also for users who are signed in to the legacy UI
        self.client.force_login(self.user)
        self.assert_opens(reverse("landing:landing_page"), "/ng-app/")

    def test_switching_to_the_legacy_ui_makes_it_the_default(self):
        response = self.switch_ui("legacy")

        self.assertRedirects(response, "/app/", fetch_redirect_response=False)
        self.assertGreater(response.cookies[UI_COOKIE]["max-age"], 0)
        self.assert_opens(reverse("landing:landing_page"), reverse("two_factor:login"))
        self.client.force_login(self.user)
        self.assert_opens(reverse("landing:landing_page"), "/app/")

    def test_the_preference_outlives_signing_out(self):
        self.client.force_login(self.user)
        self.switch_ui("legacy")

        self.assertRedirects(self.client.post(reverse("landing:logout")), reverse("two_factor:login"), fetch_redirect_response=False)

        self.assert_opens(reverse("landing:landing_page"), reverse("two_factor:login"))

    def test_switching_back_to_the_new_ui_makes_it_the_default_again(self):
        self.switch_ui("legacy")

        self.assertRedirects(self.switch_ui("new"), "/ng-app/", fetch_redirect_response=False)

        self.assert_opens(reverse("landing:landing_page"), "/ng-app/")

    def test_the_legacy_ui_opens_without_the_preference(self):
        # Signed-out users get the legacy UI's sign-in page, not the default UI's
        response = self.client.get("/app/", follow=True)
        self.assertRedirects(response, f"{reverse('two_factor:login')}?next=/app/")
        self.assertContains(response, reverse("landing:switch_ui", args=["new"]))

        self.client.force_login(self.user)
        self.assertContains(self.client.get("/app/"), reverse("landing:switch_ui", args=["new"]))

    def test_signing_in_returns_to_the_page_that_required_it(self):
        auth = {"custom_login_view-current_step": "auth", "auth-username": self.user.username, "auth-password": "test_password"}
        for path, url in (("/app/?code=abc", "/app/?code=abc"), ("https://example.com/", "/app/")):
            login_url = f"{reverse('two_factor:login')}?{urlencode({'next': path})}"

            self.assertRedirects(Client().post(login_url, auth), url, fetch_redirect_response=False)

    def test_signing_out_of_django_opens_its_own_sign_in_page(self):
        self.client.force_login(self.user)

        self.assertRedirects(self.client.post(reverse("landing:logout")), reverse("two_factor:login"))

    def test_unrecognized_preferences_open_the_new_ui(self):
        self.client.cookies[UI_COOKIE] = "other"

        self.assert_opens(reverse("landing:landing_page"), "/ng-app/")

    @override_settings(DEBUG=False)
    def test_error_pages_open_the_preferred_ui(self):
        self.assert_opens("/missing/", "/ng-app/")

        self.switch_ui("legacy")
        self.assert_opens("/missing/", "/app/#?http_error=404")

    @override_settings(DEBUG=False)
    def test_a_new_ui_that_is_not_built_opens_the_legacy_ui(self):
        with tempfile.TemporaryDirectory() as static_root, override_settings(STATIC_ROOT=static_root):
            for path in ("/", "/ng-app", "/ng-app/", "/ng-app/dashboard"):
                # Follows every redirect, and raises an error for a loop
                response = self.client.get(path, follow=True)

                self.assertIn(("/app/#?http_error=404", 302), response.redirect_chain)
                self.assertEqual((response.status_code, response.request["PATH_INFO"]), (200, reverse("two_factor:login")))
