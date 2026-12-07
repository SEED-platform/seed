"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import os
from datetime import timedelta
from urllib.parse import urlsplit

from django.utils.translation import gettext_lazy as _
from kombu.serialization import register

from seed.serializers.celery import CeleryDatetimeSerializer

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GDAL_LIBRARY_PATH = os.environ.get("GDAL_LIBRARY_PATH")
GEOS_LIBRARY_PATH = os.environ.get("GEOS_LIBRARY_PATH")

PROTOCOL = os.environ.get("PROTOCOL", "https")

DATA_UPLOAD_MAX_MEMORY_SIZE = None

ASGI_APPLICATION = "config.asgi.seed"

TIME_ZONE = "America/Los_Angeles"
USE_TZ = True
SITE_ID = 1

USE_I18N = True
LANGUAGES = (
    ("en-us", _("English")),
    ("fr-ca", _("French (Canada)")),
    ("es", _("Spanish")),
)
LOCALE_PATHS = ("locale",)
LANGUAGE_CODE = "en-us"

SECRET_KEY = os.environ.get("SECRET_KEY", "default-ns=nb-w)#2ue-mtu!s&2krzfee1-t)^z7y8gyrp6mx^d*weifh")

CSRF_COOKIE_SAMESITE = "Strict"

SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
# Default to expiring cookies after 2 weeks
SESSION_COOKIE_AGE = int(os.environ.get("COOKIE_EXPIRATION", 1_209_600))  # noqa: PLW1508
# This must be `Lax` so that emailed invitation links work as expected
SESSION_COOKIE_SAMESITE = "Lax"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "seed", "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.i18n",
                "django.template.context_processors.debug",
                "django.template.context_processors.media",
                "django.template.context_processors.static",
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
                "config.template_context.session_key",
                "seed.context_processors.global_vars",
            ],
        },
    },
    {
        # For templates that users write: no tag libraries of installed apps, and no loaders
        "NAME": "user_templates",
        "BACKEND": "seed.utils.user_templates.BuiltinsOnlyTemplates",
        "DIRS": [],
        "APP_DIRS": False,
        "OPTIONS": {"loaders": []},
    },
]
MIDDLEWARE = (
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.BrokenLinkEmailsMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Last, so that it can replace the response of a locked-out login
    "axes.middleware.AxesMiddleware",
)

ROOT_URLCONF = "config.urls"

DJANGO_CORE_APPS = (
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.flatpages",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.sites",
    "django.contrib.humanize",
    "django.contrib.admin",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "django.contrib.postgres",
    "compressor",
    "django_extensions",
    "django_filters",
    "rest_framework",
    "post_office",
    "django_celery_beat",
    "treebeard",
    "django_otp",
    "django_otp.plugins.otp_static",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_email",  # <- if you want email capability.
    "two_factor",
    "two_factor.plugins.phonenumber",  # <- if you want phone number capability.
    "two_factor.plugins.email",  # <- if you want email capability.
    # "two_factor.plugins.yubikey",  # <- for yubikey capability.
    "rest_framework_simplejwt",
    "axes",
)

SEED_CORE_APPS = (
    "config",
    "seed.public",
    "seed.data_importer",
    "seed",
    "seed.lib.superperms.orgs",
    "seed.docs",
    "drf_spectacular",
    "drf_spectacular_sidecar",  # self-hosted Swagger UI assets
)

# Added by Ashray Wadhwa (08/19/2020)
POST_OFFICE = {
    "BACKENDS": {
        "default": "smtp.EmailBackend",
        "post_office_backend": "django.core.mail.backends.console.EmailBackend",
    },
    "CELERY_ENABLED": True,
    # Organization owners write the email templates. post_office validates them with this engine and uses it to render
    # emails on delivery, but `mail.send` renders with the default engine, so SEED renders them itself (postoffice.py)
    "TEMPLATE_ENGINE": "user_templates",
}

# Apps with tables created by migrations, but which 3rd-party apps depend on.
# Internal apps can resolve this via South's depends_on.
HIGH_DEPENDENCY_APPS = ("seed.landing",)  # 'landing' contains SEEDUser

INSTALLED_APPS = HIGH_DEPENDENCY_APPS + DJANGO_CORE_APPS + SEED_CORE_APPS

# apps to auto load name spaced URLs for JS use (see seed.urls)
SEED_URL_APPS = ("seed",)

MEDIA_URL = "/api/v3/media/"
MEDIA_ROOT = os.path.join(BASE_DIR, "media")

COMPRESS_CACHEABLE_PRECOMPILERS = ("text/x-scss",)
COMPRESS_FILTERS = {
    "css": [
        "compressor.filters.css_default.CssAbsoluteFilter",
        "compressor.filters.cssmin.rCSSMinFilter",
    ],
    "js": [
        "compressor.filters.jsmin.rJSMinFilter",
    ],
}
SASS_COMPILER_PATH = os.path.join(BASE_DIR, "node_modules", "sass", "sass.js")
COMPRESS_PRECOMPILERS = (("text/x-scss", f'node "{SASS_COMPILER_PATH}" --style=compressed {{infile}} {{outfile}}'),)

STATIC_URL = "/static/"
STATIC_ROOT = os.path.join(BASE_DIR, "collected_static")
STATICFILES_DIRS = [os.path.join(BASE_DIR, "vendors")]
STATICFILES_FINDERS = (
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
    "compressor.finders.CompressorFinder",
)
AWS_QUERYSTRING_AUTH = False

# django-longer-username-and-email
REQUIRE_UNIQUE_EMAIL = False

LOGGING = {
    "version": 1,
    "disable_existing_loggers": True,
    "formatters": {
        "plain": {"format": "%(message)s"},
        "verbose": {
            "format": "%(levelname)5.5s %(asctime)24.24s %(name).20s line \
            %(lineno)d\n%(pathname)s\n%(message)s"
        },
        "abbreviated": {"format": "%(name)20.20s:%(lineno)05d %(message).55s"},
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "abbreviated_console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "abbreviated",
        },
        "verbose_console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "loggers": {
        "": {
            "level": "INFO",
            "handlers": ["console"],
        }
    },
}

LOGIN_REDIRECT_URL = "/app/"

APPEND_SLASH = True

# Register our custom JSON serializer so we can serialize datetime objects in celery.
register(
    "seed_json",
    CeleryDatetimeSerializer.seed_dumps,
    CeleryDatetimeSerializer.seed_loads,
    content_type="application/json",
    content_encoding="utf-8",
)
CELERY_WORKER_MAX_TASKS_PER_CHILD = 1
CELERY_ACCEPT_CONTENT = ["seed_json", "pickle"]
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_SERIALIZER = "seed_json"
CELERY_RESULT_SERIALIZER = "seed_json"
CELERY_RESULT_EXPIRES = 86400  # 24 hours
CELERY_TASK_COMPRESSION = "gzip"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# Keep the legacy email settings until django-post-office and django-ses
# support Django's MAILERS configuration.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
SERVER_EMAIL = "info@seed-platform.org"
PASSWORD_RESET_EMAIL = SERVER_EMAIL
DEFAULT_FROM_EMAIL = SERVER_EMAIL

AUTH_USER_MODEL = "landing.SEEDUser"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {
            "min_length": 8,
        },
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "seed.validators.PasswordUppercaseCharacterValidator",
        "OPTIONS": {
            "quantity": 1,
        },
    },
    {
        "NAME": "seed.validators.PasswordLowercaseCharacterValidator",
        "OPTIONS": {
            "quantity": 1,
        },
    },
    {
        "NAME": "seed.validators.PasswordDigitValidator",
        "OPTIONS": {
            "quantity": 1,
        },
    },
]
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

# Django Rest Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "seed.authentication.SEEDSessionAuthentication",
        "seed.authentication.SEEDAuthentication",
    ),
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_PAGINATION_CLASS": "seed.utils.pagination.ResultsListPagination",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_SCHEMA_CLASS": "seed.utils.api_schema.SEEDAutoSchema",
    "PAGE_SIZE": 25,
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "DATETIME_INPUT_FORMATS": ("%Y:%m:%d", "iso-8601", "%Y-%m-%d"),
    "EXCEPTION_HANDLER": "seed.exception_handler.custom_exception_handler",
    # The number of proxies in front of SEED, which decides the client IP address that rate limits and login lockouts
    # use (`seed.landing.throttling.get_client_ip`). With 0, X-Forwarded-For is ignored
    "NUM_PROXIES": int(os.environ.get("NUM_PROXIES", "0")),
    # Requests per client IP address, for `seed.landing.throttling` (`None`, or an empty variable, disables a limit)
    "DEFAULT_THROTTLE_RATES": {
        "login": os.environ.get("LOGIN_THROTTLE_RATE", "30/minute") or None,
        "account_email": os.environ.get("ACCOUNT_EMAIL_THROTTLE_RATE", "10/hour") or None,
    },
}

# Lock out logins after repeated failures (django-axes). Lockouts are per username and client IP address, so that
# someone else's failed attempts can't lock a user out. Attempts are counted in the cache
AUTHENTICATION_BACKENDS = ["axes.backends.AxesStandaloneBackend", "django.contrib.auth.backends.ModelBackend"]
AXES_HANDLER = "axes.handlers.cache.AxesCacheHandler"
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_FAILURE_LIMIT = int(os.environ.get("AXES_FAILURE_LIMIT", "10"))
AXES_COOLOFF_TIME = timedelta(minutes=int(os.environ.get("AXES_COOLOFF_MINUTES", "15")))
AXES_RESET_ON_SUCCESS = True
# End lockouts on schedule, rather than extending them with each attempt (including the user's own) while locked out
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
AXES_CLIENT_IP_CALLABLE = "seed.landing.throttling.get_client_ip"
AXES_LOCKOUT_TEMPLATE = "landing/too_many_requests.html"
AXES_ENABLE_RETRY_AFTER_HEADER = True

SPECTACULAR_SETTINGS = {
    "TITLE": "SEED API",
    "DESCRIPTION": "SEED Platform API Documentation",
    "VERSION": "v3",
    # Filter operations by the requesting user's permissions
    "SERVE_PUBLIC": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "SERVE_INCLUDE_SCHEMA": False,
    # Always define the JWT scheme referenced by `SEEDAuthentication` (see `seed.utils.api_schema`)
    "APPEND_COMPONENTS": {"securitySchemes": {"jwtAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}}},
    # Keep the API version in operation IDs (e.g., `v3_properties_list`); `SEEDAutoSchema` tags by resource
    "SCHEMA_PATH_PREFIX": r"/api",
    # Separate request/response components so read-only fields aren't shown as inputs
    "COMPONENT_SPLIT_REQUEST": True,
    # Don't describe operations with the docstrings of SEED's base viewsets
    "GET_LIB_DOC_EXCLUDES": "seed.utils.api_schema.get_seed_lib_doc_excludes",
    # Names for choice sets shared by several fields
    "ENUM_NAME_OVERRIDES": {
        "ComplianceMetricTypeEnum": ["Target > Actual for Compliance", "Target < Actual for Compliance"],
        "GoalTypeEnum": "seed.models.goals.GOAL_TYPE_CHOICES",
        "SuccessStatusEnum": ["success"],
    },
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {
        "docExpansion": "none",
        "tagsSorter": "alpha",
        "filter": False,
        "defaultModelsExpandDepth": -1,
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "TOKEN_OBTAIN_SERIALIZER": "seed.landing.serializers.SeedTokenObtainPairSerializer",
    "ROTATE_REFRESH_TOKENS": True,
}


def env_var(key, default=None):
    return os.environ.get(key, default)


def yn(s: bool | str) -> bool:
    if isinstance(s, bool):
        return s
    if isinstance(s, str):
        return s.lower() in ["y", "yes", "t", "true", "on", "1"]
    return False


EEEJ_LOAD_SMALL_TEST_DATASET = yn(os.environ.get("EEEJ_LOAD_SMALL_TEST_DATASET", "False"))

BSYNCR_SERVER_HOST = os.environ.get("BSYNCR_SERVER_HOST")
BSYNCR_SERVER_PORT = os.environ.get("BSYNCR_SERVER_PORT", "80")

# BUILDINGSYNC DEFAULT VERSION in SEED (don't include the v)
# This will be used as the default version in various places within SEED (BETTER export, BSync File import, etc.)
# It will also be used by the Audit Template import/export (ensure this is coordinated with AT)
BUILDINGSYNC_VERSION = os.environ.get("BUILDINGSYNC_VERSION", "2.7.0")

# LBNL's BETTER tool host location
BETTER_HOST = os.environ.get("BETTER_HOST", "https://better.lbl.gov")


# Deployment-specific presentation and integration policy. Unset values preserve SEED's defaults.
def deployment_image_url(name):
    url = os.environ.get(name, "").strip()
    if url:
        parts = urlsplit(url)
        if (
            parts.scheme
            or parts.netloc
            or parts.query
            or parts.fragment
            or not parts.path.startswith("/branding/")
            or ".." in parts.path.split("/")
        ):
            raise ValueError(f"{name} must be a path under /branding/ (for example, /branding/logo.svg)")
    return url


SEED_BRAND_LOGO_URL = deployment_image_url("SEED_BRAND_LOGO_URL")
SEED_HOME_HERO_IMAGE_URL = deployment_image_url("SEED_HOME_HERO_IMAGE_URL")
SEED_HOME_HEADING = os.environ.get("SEED_HOME_HEADING", "")
SEED_HOME_TEXT = os.environ.get("SEED_HOME_TEXT", "")
SEED_LOGIN_HEADING = os.environ.get("SEED_LOGIN_HEADING", "")
SEED_LOGIN_TEXT = os.environ.get("SEED_LOGIN_TEXT", "")
SEED_HOME_CONTENT_MODE = os.environ.get("SEED_HOME_CONTENT_MODE", "default")
SEED_HIDDEN_NAVIGATION = [item.strip() for item in os.environ.get("SEED_HIDDEN_NAVIGATION", "").split(",") if item.strip()]
SEED_SALESFORCE_ENABLED = yn(os.environ.get("SEED_SALESFORCE_ENABLED", "true"))
SEED_BETTER_ENABLED = yn(os.environ.get("SEED_BETTER_ENABLED", "true"))
SEED_BRANDING_ROOT = os.path.join(BASE_DIR, "branding")

# Audit Template Production Host
AUDIT_TEMPLATE_HOST = os.environ.get("AUDIT_TEMPLATE_HOST", "https://buildingenergyscore.energy.gov")

# Path appended to the site domain for the Salesforce OAuth callback. Unset means the
# legacy AngularJS UI; set to "/ng-app/salesforce-login" to send a deployment to the Angular UI.
# Must match a callback URL registered on the Salesforce external client app.
SALESFORCE_REDIRECT_URI_ENDING = os.environ.get("SALESFORCE_REDIRECT_URI_ENDING")

# Google reCAPTCHA env variable for self-registration. SITE_KEY defaults
# to the key registered for SEED. Override it needing to test.
# https://developers.google.com/recaptcha/docs/faq#id-like-to-run-automated-tests-with-recaptcha.-what-should-i-do
GOOGLE_RECAPTCHA_SITE_KEY = os.environ.get("GOOGLE_RECAPTCHA_SITE_KEY", "6LexR2MaAAAAAMkCFmLaucT0KwSfx0PjiX-cf6rV")
GOOGLE_RECAPTCHA_SECRET_KEY = os.environ.get("GOOGLE_RECAPTCHA_SECRET_KEY")

# Certification
# set this for a default validity_duration
# should be an integer representing a number of days
# GREEN_ASSESSMENT_DEFAULT_VALIDITY_DURATION=5 * 365
GREEN_ASSESSMENT_DEFAULT_VALIDITY_DURATION = None

# Number of seconds an emailed two-factor authentication code remains valid
OTP_EMAIL_TOKEN_VALIDITY = int(os.environ.get("OTP_EMAIL_TOKEN_VALIDITY", "1800"))
OTP_EMAIL_BODY_TEMPLATE = "Your Token for SEED-Platform login is: {{ token }}"

# Config self registration
# Allow self-registration. By default, users can only join by invitation
INCLUDE_ACCT_REG = os.environ.get("INCLUDE_ACCT_REG", "false").lower() == "true"
