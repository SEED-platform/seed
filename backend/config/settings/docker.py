"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:author nicholas.long@nlr.gov
:description File contains settings needed to run SEED with docker
"""

import logging
import os
import sys
from urllib.parse import quote

from kombu import Exchange, Queue

from config.settings.common import *  # noqa: F403

# Gather all the settings from the docker environment variables
ENV_VARS = [
    "POSTGRES_DB",
    "POSTGRES_PORT",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
]

# See the django docs for more info on these env vars:
# https://docs.djangoproject.com/en/3.0/topics/email/#smtp-backend
SMTP_ENV_VARS = ["EMAIL_HOST", "EMAIL_PORT", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "EMAIL_USE_TLS", "EMAIL_USE_SSL"]

# The optional vars will set the SERVER_EMAIL information as needed
OPTIONAL_ENV_VARS = [
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SES_REGION_NAME",
    "AWS_SES_REGION_ENDPOINT",
    "SERVER_EMAIL",
    "REDIS_PASSWORD",
    "REDIS_HOST",
    "REDIS_AWS_ELASTICACHE",
    "DJANGO_EMAIL_BACKEND",
    "POSTGRES_HOST",
    *SMTP_ENV_VARS,
]

for loc in ENV_VARS + OPTIONAL_ENV_VARS:
    locals()[loc] = env_var(loc)

for loc in ENV_VARS:
    if not locals().get(loc):
        raise RuntimeError(f"{loc} Not defined as env variables")

# Add any env variables that should be booleans to this list
BOOL_ENV_VARS = ["EMAIL_USE_TLS", "EMAIL_USE_SSL"]

for loc in BOOL_ENV_VARS:
    locals()[loc] = yn(locals().get(loc, ""))

# TLS certificate verification is optional
EMAIL_VERIFY_TLS = yn(env_var("EMAIL_VERIFY_TLS", "true"))

# parsed, so that, e.g., "False" turns these off
DEBUG = yn(env_var("Debug", "false"))
COMPRESS_ENABLED = True
COMPRESS_OFFLINE = True
COMPRESS_STORAGE = "compressor.storage.BrotliCompressorFileStorage"

# Make sure to disable secure cookies and csrf when using Cloudflare
SESSION_COOKIE_SECURE = yn(env_var("SESSION_COOKIE_SECURE", "false"))
CSRF_COOKIE_SECURE = yn(env_var("CSRF_COOKIE_SECURE", "false"))

# Trust the original request scheme forwarded by nginx so Django can perform
# secure-origin and CSRF checks correctly behind reverse proxies.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# The bundled nginx is the one proxy in front of SEED, and it appends the client's address to X-Forwarded-For. Add the
# number of other proxies (e.g., a load balancer) in front of it, or rate limits and login lockouts use their address
REST_FRAMEWORK["NUM_PROXIES"] = int(env_var("NUM_PROXIES", "1"))

ALLOWED_HOSTS_ENV = env_var("ALLOWED_HOSTS")
if ALLOWED_HOSTS_ENV:
    ALLOWED_HOSTS = [host.strip() for host in ALLOWED_HOSTS_ENV.split(",") if host.strip()]
else:
    ALLOWED_HOSTS = ["*"]
    print(
        "WARNING: ALLOWED_HOSTS isn't set, so SEED accepts any Host header. Set it to the host names that SEED serves, "
        "plus localhost for the health check (see docs/source/docker.rst)",
        file=sys.stderr,  # stdout may be a manage.py command's data
    )

# By default we are using SES as our email client. If you would like to use
# another backend (e.g., SMTP), then please update this model to support both and
# create a pull request.
# Keep the legacy email settings until django-post-office and django-ses
# support Django's MAILERS configuration.
EMAIL_BACKEND = env_var("DJANGO_EMAIL_BACKEND", "django_ses.SESBackend")
PASSWORD_RESET_EMAIL = SERVER_EMAIL
DEFAULT_FROM_EMAIL = SERVER_EMAIL
# extends common's settings, which include the engine for the email templates that users write
POST_OFFICE = {
    **POST_OFFICE,
    "BACKENDS": {
        "default": EMAIL_BACKEND,
        "post_office_backend": EMAIL_BACKEND,
    },
}

# PostgreSQL DB config
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env_var("POSTGRES_DB"),
        "USER": env_var("POSTGRES_USER"),
        "PASSWORD": env_var("POSTGRES_PASSWORD"),
        "HOST": env_var("POSTGRES_HOST", "db-postgres"),
        "PORT": env_var("POSTGRES_PORT"),
    }
}

# Setting all redis key timeouts to 15 minutes (in seconds)
REDIS_KEY_TIMEOUT = 900

# Redis / Celery config
if "REDIS_AWS_ELASTICACHE" in os.environ:
    CELERY_BROKER_URL = f"rediss://:{quote(env_var('REDIS_PASSWORD', ''), safe='')}@{env_var('REDIS_HOST')}:6379/1?ssl_cert_reqs=required"

    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": CELERY_BROKER_URL,
            "TIMEOUT": REDIS_KEY_TIMEOUT,
        }
    }
elif "REDIS_PASSWORD" in os.environ:
    CELERY_BROKER_URL = f"redis://:{quote(env_var('REDIS_PASSWORD'), safe='')}@{env_var('REDIS_HOST', 'db-redis')}:6379/1"

    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": CELERY_BROKER_URL,
            "TIMEOUT": REDIS_KEY_TIMEOUT,
        }
    }
else:
    CELERY_BROKER_URL = f"redis://{env_var('REDIS_HOST', 'db-redis')}:6379/1"

    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": CELERY_BROKER_URL,
            "TIMEOUT": REDIS_KEY_TIMEOUT,
        }
    }

CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_TASK_DEFAULT_QUEUE = "seed-docker"
CELERY_TASK_QUEUES = (Queue(CELERY_TASK_DEFAULT_QUEUE, Exchange(CELERY_TASK_DEFAULT_QUEUE), routing_key=CELERY_TASK_DEFAULT_QUEUE),)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"level": "ERROR", "class": "logging.StreamHandler"}},
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "ERROR"),
        },
    },
}

refuse_insecure_keys(SECRET_KEY, SIMPLE_JWT)

# SENTRY_RAVEN_DSN is the deprecated name of SENTRY_DSN, from before Raven was replaced by sentry-sdk
sentry_dsn = env_var("SENTRY_DSN") or env_var("SENTRY_RAVEN_DSN")
if sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration, ignore_logger_for_events

    sentry_sdk.init(
        dsn=sentry_dsn,
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            # Report logged errors as events (as sentry-sdk 2.x did by default) without sending Sentry Logs
            LoggingIntegration(level=None, event_level=logging.ERROR),
        ],
        # Set traces_sample_rate to 1.0 to capture 100%
        # of traces for performance monitoring.
        # We recommend adjusting this value in production.
        traces_sample_rate=0.25,
        # Filter the values of local variables with sensitive names (e.g., password, token, api_key, cookie) out of
        # stack frames, as sentry-sdk 2.x did by default
        data_collection={"stack_frame_variables": {"mode": "denylist", "terms": ["cookie"]}},
    )
    # Django answers requests for hosts that aren't in ALLOWED_HOSTS (e.g., scanners using the server's IP address) with
    # a 400, but logs each one as an error. ignore_logger only filters Sentry Logs, not events
    ignore_logger_for_events("django.security.DisallowedHost")
