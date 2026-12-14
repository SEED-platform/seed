"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:author nicholas.long@nlr.gov
:description File contains settings needed to run SEED with docker
"""

# use importlib module to find the local_untracked file rather than a hard-coded path
import importlib
import os
from urllib.parse import quote

from kombu import Exchange, Queue

from config.settings.common import *  # noqa: F403

# override MEDIA_URL (requires nginx which dev stack doesn't use)
MEDIA_URL = "/media/"

# Gather all the settings from the docker environment variables
ENV_VARS = ["POSTGRES_DB", "POSTGRES_PORT", "POSTGRES_USER", "POSTGRES_PASSWORD"]

for loc in ENV_VARS:
    locals()[loc] = os.environ.get(loc)

for loc in ENV_VARS:
    if not locals().get(loc):
        raise RuntimeError(f"{loc} Not defined as env variables")

DEBUG = True
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
compress = False
COMPRESS_ENABLED = compress
COMPRESS_OFFLINE = compress

ALLOWED_HOSTS = ["*"]

# LBNL's BETTER tool host
# BETTER_HOST = env_var('BETTER_HOST', 'https://better.lbl.gov')
BETTER_HOST = env_var("BETTER_HOST", "https://better-lbnl-staging.herokuapp.com")
# BETTER_HOST = env_var('BETTER_HOST', 'https://better-lbnl-development.herokuapp.com')

# Audit Template Production Host
AUDIT_TEMPLATE_HOST = env_var("AUDIT_TEMPLATE_HOST", "https://api.labworks.org")

# PostgreSQL DB config
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env_var("POSTGRES_DB"),
        "USER": env_var("POSTGRES_USER"),
        "PASSWORD": env_var("POSTGRES_PASSWORD"),
        "HOST": "db-postgres",
        "PORT": env_var("POSTGRES_PORT"),
    }
}

# Redis / Celery config
if "REDIS_PASSWORD" in os.environ:
    CELERY_BROKER_URL = f"redis://:{quote(env_var('REDIS_PASSWORD'), safe='')}@{env_var('REDIS_HOST', 'db-redis')}:6379/1"
else:
    CELERY_BROKER_URL = f"redis://{env_var('REDIS_HOST', 'db-redis')}:6379/1"

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": CELERY_BROKER_URL,
    }
}

CELERY_RESULT_BACKEND = CELERY_BROKER_URL

CELERY_TASK_DEFAULT_QUEUE = "seed-docker"
# note - Queue and Exchange objects are imported in common.py
CELERY_TASK_QUEUES = (Queue(CELERY_TASK_DEFAULT_QUEUE, Exchange(CELERY_TASK_DEFAULT_QUEUE), routing_key=CELERY_TASK_DEFAULT_QUEUE),)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"level": "ERROR", "class": "logging.StreamHandler"}},
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "DEBUG"),
        },
    },
}


local_untracked_spec = importlib.util.find_spec("config.settings.local_untracked")
if local_untracked_spec is None:
    print("Unable to find the local_untracked in config/settings/local_untracked.py; Continuing with base settings...")
else:
    from config.settings.local_untracked import *  # noqa: F403

# Salesforce testing: the My Domain URL (e.g., https://example.my.salesforce.com) and OAuth 2.0 Client Credentials of
# an External Client App, from env vars unless local_untracked sets them
SF_DOMAIN = globals().get("SF_DOMAIN", env_var("SF_DOMAIN", ""))
SF_CONSUMER_KEY = globals().get("SF_CONSUMER_KEY", env_var("SF_CONSUMER_KEY", ""))
SF_CONSUMER_SECRET = globals().get("SF_CONSUMER_SECRET", env_var("SF_CONSUMER_SECRET", ""))
