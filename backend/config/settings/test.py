"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

# use importlib module to find the local_untracked file rather than a hard-coded path
import importlib.util
import logging
import os

from config.settings.common import *  # noqa: F403

PASSWORD_HASHERS = ("django.contrib.auth.hashers.MD5PasswordHasher",)

DEBUG = True
SESSION_COOKIE_SECURE = False

# override this in local_untracked.py
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": "seed",
        "USER": "postgres",
        "PASSWORD": "postgres",
        "HOST": "127.0.0.1",
        "PORT": "",
    },
}

# These celery variables can be overridden by the local_untracked values
CELERY_BROKER_BACKEND = "memory"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

TESTING_MAPQUEST_API_KEY = os.environ.get("TESTING_MAPQUEST_API_KEY", "<your_key_here>")

REQUIRE_UNIQUE_EMAIL = False

INTERNAL_IPS = ("127.0.0.1",)

COMPRESS_ENABLED = False
if "COMPRESS_ENABLED" not in locals() or not COMPRESS_ENABLED:
    COMPRESS_PRECOMPILERS = ()
    COMPRESS_FILTERS = {
        "css": ["compressor.filters.css_default.CssAbsoluteFilter"],
        "js": [],
    }

ALLOWED_HOSTS = ["*"]


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"level": "DEBUG", "class": "logging.StreamHandler"},
    },
    "loggers": {
        # the name of the logger, if empty, then this is the default logger
        "": {
            "level": os.getenv("DJANGO_LOG_LEVEL", "ERROR"),
            "handlers": ["console"],
        },
        "celery": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "celery.app.trace": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}


local_untracked_spec = importlib.util.find_spec("config.settings.local_untracked")
if local_untracked_spec is None:
    raise RuntimeError("Unable to find the local_untracked in config/settings/local_untracked.py")
else:
    from config.settings.local_untracked import *  # noqa: F403

# Use a test-only PostGIS backend that pauses Timescale background workers
# while Django clones the template test database for parallel runs.
DATABASES["default"]["ENGINE"] = "seed.backends.postgis_timescaledb_tests"
DATABASES["default"]["CONN_MAX_AGE"] = 0
TEST_RUNNER = "seed.backends.postgis_timescaledb_tests.runner.ParallelTestRunner"
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "seed-tests",
    }
}

from config.settings._test_overrides import *  # noqa: E402, F403

# suppress some logging on faker -- only show warnings or greater
logging.getLogger("faker.factory").setLevel(logging.ERROR)
logging.disable(logging.WARNING)

# Salesforce testing: the My Domain URL (e.g., https://example.my.salesforce.com) and OAuth 2.0 Client Credentials of
# an External Client App, from env vars unless local_untracked sets them
SF_DOMAIN = globals().get("SF_DOMAIN", os.environ.get("SF_DOMAIN", ""))
SF_CONSUMER_KEY = globals().get("SF_CONSUMER_KEY", os.environ.get("SF_CONSUMER_KEY", ""))
SF_CONSUMER_SECRET = globals().get("SF_CONSUMER_SECRET", os.environ.get("SF_CONSUMER_SECRET", ""))

# load small EEEJ dataset for testing
EEEJ_LOAD_SMALL_TEST_DATASET = yn(os.environ.get("EEEJ_LOAD_SMALL_TEST_DATASET", "True"))
