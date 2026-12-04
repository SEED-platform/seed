"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:description Docker-based test settings with parallel-safe database cloning
"""

from config.settings.docker_dev import *  # noqa: F403

CELERY_BROKER_BACKEND = "memory"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

TESTING_MAPQUEST_API_KEY = env_var("TESTING_MAPQUEST_API_KEY", "<your_key_here>")

DATABASES["default"]["ENGINE"] = "seed.backends.postgis_timescaledb_tests"
DATABASES["default"]["CONN_MAX_AGE"] = 0
TEST_RUNNER = "seed.backends.postgis_timescaledb_tests.runner.ParallelTestRunner"

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "seed-docker-tests",
    }
}

from config.settings._test_overrides import *  # noqa: E402, F403

# Salesforce testing: the My Domain URL (e.g., https://example.my.salesforce.com) and OAuth 2.0 Client Credentials of
# an External Client App, from env vars unless local_untracked sets them
SF_DOMAIN = globals().get("SF_DOMAIN", env_var("SF_DOMAIN", ""))
SF_CONSUMER_KEY = globals().get("SF_CONSUMER_KEY", env_var("SF_CONSUMER_KEY", ""))
SF_CONSUMER_SECRET = globals().get("SF_CONSUMER_SECRET", env_var("SF_CONSUMER_SECRET", ""))

LOGGING = {
    **LOGGING,
    "loggers": {
        **LOGGING.get("loggers", {}),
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
