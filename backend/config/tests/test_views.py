"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import tempfile
from pathlib import Path

import pytest
from django.apps import apps
from django.contrib.staticfiles.finders import AppDirectoriesFinder
from django.core.management import call_command
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import Resolver404, resolve, reverse

from config.views import debug_static_serve
from seed.landing.models import SEEDUser as User


class RobotsTests(TestCase):
    def test_robots(self):
        response = self.client.get(reverse("robots_txt"))
        self.assertEqual(200, response.status_code)

    def test_sentry_debug_is_only_routed_in_debug(self):
        # It raises an error on purpose, so anyone could use up the Sentry quota. The test runner turns DEBUG off
        with pytest.raises(Resolver404):
            resolve("/sentry-debug/")


class DebugStaticServeTests(SimpleTestCase):
    """The test runner turns DEBUG off before the URLconf is loaded, so call the view directly"""

    def test_serves_only_what_collectstatic_collects(self):
        request = RequestFactory().get("/static/")
        for path in ("pnpm-lock.yaml", "package.json", "seed/AGENTS.md", "node_modules/ol-ext/index.html", ".git/config"):
            with self.subTest(path=path), pytest.raises(Http404):
                debug_static_serve(request, path)
        self.assertEqual(200, debug_static_serve(request, "seed/js/seed.js").status_code)

        collected = [
            path.replace("\\", "/")
            for path, _ in AppDirectoriesFinder(app_names=["seed"]).list(apps.get_app_config("staticfiles").ignore_patterns)
        ]
        self.assertIn("seed/js/seed.js", collected)
        self.assertNotIn("seed/AGENTS.md", collected)


class ApiSchemaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="schema@demo.com", email="schema@demo.com", password="test_pass")
        self.client.force_login(self.user)

    def test_swagger_ui(self):
        response = self.client.get(reverse("schema-swagger-ui"))
        self.assertEqual(200, response.status_code)
        self.assertContains(response, 'id="swagger-ui"')
        self.assertContains(response, "drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js")

    def test_angular_schema_url_returns_json(self):
        # The Angular frontend's API page fetches the schema from this URL and passes it to Swagger UI unchanged
        response = self.client.get(reverse("schema-swagger-ui"), {"format": "openapi"})
        self.assertEqual(200, response.status_code)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        schema = response.json()
        self.assertTrue(schema["openapi"].startswith("3."))
        self.assertIn("/api/v3/properties/", schema["paths"])
        # Without servers, Swagger UI sends requests to the origin of the page displaying it
        self.assertNotIn("servers", schema)

    def test_schema(self):
        response = self.client.get(reverse("schema"), {"format": "json"})
        self.assertEqual(200, response.status_code)
        self.assertIn("/api/v3/properties/", response.json()["paths"])

    def test_schema_allows_anonymous(self):
        # The API documentation is public by design (see docs/source/api.rst)
        self.client.logout()
        for name in ("schema", "schema-swagger-ui"):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertEqual(200, response.status_code)

    def test_list_responses_are_arrays(self):
        # These list actions return bare JSON arrays rather than paginated or enveloped results
        paths = self.client.get(reverse("schema"), {"format": "json"}).json()["paths"]
        for path in (
            "/api/v3/data_loggers/",
            "/api/v3/properties/{property_pk}/meters/{meter_pk}/readings/",
            "/api/v3/properties/{property_pk}/sensors/",
        ):
            with self.subTest(path=path):
                schema = paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
                self.assertEqual(schema["type"], "array")
                self.assertIn("id", schema["items"]["properties"])

    def test_schema_is_valid_openapi_without_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            # raises if the schema is invalid OpenAPI, or if generating it emits any warnings or errors
            # (e.g., unresolvable serializer fields, untyped path parameters, or annotations it cannot use)
            call_command(
                "spectacular", "--validate", "--fail-on-warn", "--format", "openapi-json", "--file", str(Path(tmp) / "schema.json")
            )
