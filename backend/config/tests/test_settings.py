"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase
from kombu.serialization import prepare_accept_content

from config.settings import common
from seed import celery_app

# Variables these tests set, so the ones of the environment running the tests don't leak in
SETTINGS_VARIABLES = {
    "SECRET_KEY",
    "JWT_SIGNING_KEY",
    "ALLOWED_HOSTS",
    "REDIS_PASSWORD",
    "REDIS_HOST",
    "REDIS_AWS_ELASTICACHE",
    "SENTRY_DSN",
    "SENTRY_RAVEN_DSN",
}


def run_python(code, **environment):
    """Run Python code in a new process, with the given variables and the database ones that docker.py requires"""
    env = {key: value for key, value in os.environ.items() if key not in SETTINGS_VARIABLES}
    database = {"POSTGRES_DB": "seed", "POSTGRES_PORT": "5432", "POSTGRES_USER": "seed", "POSTGRES_PASSWORD": secrets.token_urlsafe()}
    env.update({**database, **environment})
    return subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, check=False)


def import_settings(module, local=None, **environment):
    """Import a settings module in a new process with the given variables, returning the process and a few settings

    `local` replaces local_untracked.py (which dev.py imports) with a module that has the given settings
    """
    names = ["ALLOWED_HOSTS", "CELERY_BROKER_URL", "SIMPLE_JWT"]
    code = f"import json, {module} as s; print(json.dumps({{name: getattr(s, name, None) for name in {names!r}}}, default=str))"
    if local is not None:
        code = (
            "import importlib.machinery, sys, types; "
            "m = types.ModuleType('config.settings.local_untracked'); "
            "m.__spec__ = importlib.machinery.ModuleSpec(m.__name__, None); "
            f"m.__dict__.update({local!r}); sys.modules[m.__name__] = m; " + code
        )
    process = run_python(code, **environment)
    values = json.loads(process.stdout.strip().splitlines()[-1]) if process.returncode == 0 else None
    return process, values


class SecretKeyTests(SimpleTestCase):
    def test_insecure_secret_keys(self):
        for key in ("", "default-from-common", "<replace-secret-key>", "<secret key>"):
            self.assertTrue(common.is_insecure_secret_key(key), key)
        self.assertFalse(common.is_insecure_secret_key(secrets.token_urlsafe(50)))

        # Published examples are recognized by their digests
        with mock.patch.object(common, "PUBLISHED_SECRET_KEY_DIGESTS", {hashlib.sha256(b"published").hexdigest()}):
            self.assertTrue(common.is_insecure_secret_key("published"))

    def test_docker_settings_refuse_insecure_secret_keys(self):
        for environment in ({}, {"SECRET_KEY": "<replace-secret-key>"}):
            process, _ = import_settings("config.settings.docker", **environment)
            self.assertNotEqual(process.returncode, 0, environment)
            self.assertIn("SECRET_KEY isn't a key of your own", process.stderr)

        process, _ = import_settings("config.settings.docker", SECRET_KEY=secrets.token_urlsafe(50))
        self.assertEqual(process.returncode, 0, process.stderr)

        # JWT_SIGNING_KEY, if it's set, is checked the same way
        process, _ = import_settings("config.settings.docker", SECRET_KEY=secrets.token_urlsafe(50), JWT_SIGNING_KEY="<jwt-signing-key>")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("JWT_SIGNING_KEY isn't a key of your own", process.stderr)

    def test_dev_settings_refuse_insecure_secret_keys_without_debug(self):
        # DEBUG off means a production install
        process, _ = import_settings("config.settings.dev", local={"DEBUG": False})
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("SECRET_KEY isn't a key of your own", process.stderr)

        for local in ({"DEBUG": False, "SECRET_KEY": secrets.token_urlsafe(50)}, {"DEBUG": True}):
            process, _ = import_settings("config.settings.dev", local=local)
            self.assertEqual(process.returncode, 0, process.stderr)

    def test_jwt_signing_key_is_optional(self):
        _, values = import_settings("config.settings.common")
        self.assertIsNone(values["SIMPLE_JWT"].get("SIGNING_KEY"))

        _, values = import_settings("config.settings.common", JWT_SIGNING_KEY="jwt-key")
        self.assertEqual(values["SIMPLE_JWT"].get("SIGNING_KEY"), "jwt-key")


class DockerSettingsTests(SimpleTestCase):
    def test_redis_password_is_quoted(self):
        _, values = import_settings("config.settings.docker", SECRET_KEY=secrets.token_urlsafe(50), REDIS_PASSWORD="a@b/c:d")

        self.assertEqual(values["CELERY_BROKER_URL"], "redis://:a%40b%2Fc%3Ad@db-redis:6379/1")

    def test_allowed_hosts(self):
        process, values = import_settings("config.settings.docker", SECRET_KEY=secrets.token_urlsafe(50))
        self.assertEqual(values["ALLOWED_HOSTS"], ["*"])
        self.assertIn("WARNING: ALLOWED_HOSTS isn't set", process.stderr)

        _, values = import_settings(
            "config.settings.docker", SECRET_KEY=secrets.token_urlsafe(50), ALLOWED_HOSTS="seed.example.org, localhost"
        )
        self.assertEqual(values["ALLOWED_HOSTS"], ["seed.example.org", "localhost"])

    def test_sentry_ignores_disallowed_host_errors(self):
        # Django logs each request for a host outside ALLOWED_HOSTS (e.g., a scanner using the server's IP address) as an
        # error. Record the events that Sentry would send instead of sending them
        code = (
            "import json, logging, sentry_sdk, config.settings.docker; "
            "sent = []; sentry_sdk.get_client().transport.capture_envelope = sent.append; "
            "logging.getLogger('django.security.DisallowedHost').error('Invalid HTTP_HOST header'); "
            "logging.getLogger('seed').error('A real error'); "
            "events = [item.payload.json for envelope in sent for item in envelope.items if item.type == 'event']; "
            "print(json.dumps([event.get('logentry', {}).get('message') or event.get('message') for event in events]))"
        )
        process = run_python(code, SECRET_KEY=secrets.token_urlsafe(50), SENTRY_DSN="https://public@sentry.example.invalid/1")

        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout.strip().splitlines()[-1]), ["A real error"])


class TestSettingsTests(SimpleTestCase):
    def test_media_root_is_temporary(self):
        # Files that tests upload don't go into backend/media
        self.assertFalse(Path(settings.MEDIA_ROOT).resolve().is_relative_to(Path(settings.BASE_DIR).resolve()))


class CelerySerializerTests(SimpleTestCase):
    def test_celery_accepts_and_sends_only_json(self):
        # Eager tests encode task arguments but accept any content type, so only this catches a task that workers would drop
        celery_app.loader.import_default_modules()
        self.assertEqual(prepare_accept_content(celery_app.conf.accept_content), {"application/json"})
        # Result backends fall back to accept_content only when result_accept_content is unset
        result_accept_content = celery_app.conf.result_accept_content or celery_app.conf.accept_content
        self.assertEqual(prepare_accept_content(result_accept_content), {"application/json"})
        self.assertEqual(celery_app.conf.result_serializer, "seed_json")
        self.assertEqual([name for name, task in celery_app.tasks.items() if task.serializer != "seed_json"], [])
