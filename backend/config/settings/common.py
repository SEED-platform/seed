"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import hashlib
import os
from datetime import timedelta
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from kombu.serialization import register

from seed.serializers.celery import CeleryDatetimeSerializer

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GDAL_LIBRARY_PATH = os.environ.get("GDAL_LIBRARY_PATH")
GEOS_LIBRARY_PATH = os.environ.get("GEOS_LIBRARY_PATH")

PROTOCOL = os.environ.get("PROTOCOL", "https")

DATA_UPLOAD_MAX_MEMORY_SIZE = None

# Limits on the XML files in uploaded zip archives (e.g., of BuildingSync files), by their uncompressed sizes in bytes
ZIP_UPLOAD_MAX_MEMBERS = int(os.environ.get("ZIP_UPLOAD_MAX_MEMBERS", "1000"))
ZIP_UPLOAD_MAX_MEMBER_SIZE = int(os.environ.get("ZIP_UPLOAD_MAX_MEMBER_SIZE", str(100 * 1024 * 1024)))
ZIP_UPLOAD_MAX_SIZE = int(os.environ.get("ZIP_UPLOAD_MAX_SIZE", str(500 * 1024 * 1024)))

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
    "config.staticfiles.StaticFilesConfig",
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
    # Organization owners write the email templates, and SEED fills in their placeholders itself (views/v3/postoffice.py).
    # post_office still renders queued emails that have a template and a context, so it uses this restricted engine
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

# Django's own sign-in form starts a session, which the legacy UI and /api/swagger/ use. The Angular UI has its own sign-in
LOGIN_URL = "two_factor:login"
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
CELERY_ACCEPT_CONTENT = ["seed_json"]
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_SERIALIZER = "seed_json"
CELERY_RESULT_SERIALIZER = "seed_json"
CELERY_RESULT_EXPIRES = 86400  # 24 hours
CELERY_TASK_COMPRESSION = "gzip"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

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
        # Per user, for the SEED Agent's questions (`seed.agent.limits`)
        "agent": os.environ.get("SEED_AGENT_THROTTLE_RATE", "20/minute") or None,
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
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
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
# Logins (JWTs) are signed with SECRET_KEY (including one set in local_untracked.py) unless JWT_SIGNING_KEY is set. A key of
# their own can be rotated without re-encrypting the stored credentials; changing it signs everyone out of the Angular app,
# but API keys keep working
if jwt_signing_key := os.environ.get("JWT_SIGNING_KEY"):
    SIMPLE_JWT["SIGNING_KEY"] = jwt_signing_key


def env_var(key, default=None):
    return os.environ.get(key, default)


def yn(s: bool | str) -> bool:
    if isinstance(s, bool):
        return s
    if isinstance(s, str):
        return s.lower() in ["y", "yes", "t", "true", "on", "1"]
    return False


# SHA-256 digests of example SECRET_KEYs that SEED published (to prevent them from ever being used by a production instance)
PUBLISHED_SECRET_KEY_DIGESTS = {
    "9f98077041502d69cd7870b5177bb1be017d4be58d94200ddfd7047df335a439",
    "b1a72bccd56a852db644d4c56fd636732f1ced7b428e0a812a4ef95a70af3323",
    "c29a47ecb305801324b7a0d22b3105685cdf64f70831717b80768ca96f0575f2",
    "cdade06089ce74a92c96c4f90959699dc2110b693d1ae4509b6712c584bdc8df",
}


def is_insecure_secret_key(key: str) -> bool:
    """Whether `key` is unset, this file's fallback, a placeholder like `<secret key>`, or a published example"""
    return not key or key.startswith(("default", "<")) or hashlib.sha256(key.encode()).hexdigest() in PUBLISHED_SECRET_KEY_DIGESTS


INSECURE_KEY_MESSAGE = (
    "{name} isn't a key of your own (it's unset, a placeholder, or a published example), so anyone could sign in as "
    "any user. Set a new one "
    '(e.g., from `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`). See docs/source/docker.rst, and '
    "'Changing the Secret Key' in docs/source/developer_resources.rst for re-encrypting the stored credentials"
)


def refuse_insecure_keys(secret_key: str, simple_jwt: dict) -> None:
    """Refuse to start with a SECRET_KEY, or a JWT_SIGNING_KEY if it's set, that anyone could know

    SECRET_KEY signs sessions, password reset links, and (unless JWT_SIGNING_KEY is set) logins, and the stored
    third-party credentials are encrypted with it
    """
    if is_insecure_secret_key(secret_key):
        raise RuntimeError(INSECURE_KEY_MESSAGE.format(name="SECRET_KEY"))
    if "SIGNING_KEY" in simple_jwt and is_insecure_secret_key(simple_jwt["SIGNING_KEY"]):
        raise RuntimeError(INSECURE_KEY_MESSAGE.format(name="JWT_SIGNING_KEY"))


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

# In-app SEED Agent: questions about a property's uploaded documents and natural language inventory filters, answered by an
# OpenAI-compatible model server (LM Studio by default). Disabled unless SEED_AGENT_ENABLED is set. Text from the database,
# personal data in documents included, goes only to a server on this computer, a private host in SEED_AGENT_ALLOW_HTTP_HOSTS,
# or an https host in SEED_AGENT_ALLOWED_HOSTS (both comma separated). These are set by the administrator only.
SEED_AGENT_ENABLED = yn(os.environ.get("SEED_AGENT_ENABLED", "false"))
SEED_AGENT_LLM_URL = os.environ.get("SEED_AGENT_LLM_URL", "http://127.0.0.1:1234/v1")
SEED_AGENT_CHAT_MODEL = os.environ.get("SEED_AGENT_CHAT_MODEL", "")  # empty: the first non-embedding model the server lists
SEED_AGENT_EMBED_MODEL = os.environ.get("SEED_AGENT_EMBED_MODEL", "text-embedding-nomic-embed-text-v1.5")  # empty: keyword search only
SEED_AGENT_API_KEY = os.environ.get("SEED_AGENT_API_KEY", "")
SEED_AGENT_ALLOWED_HOSTS = [host.strip().lower() for host in os.environ.get("SEED_AGENT_ALLOWED_HOSTS", "").split(",") if host.strip()]
# Private hosts reached over plain http, e.g., "ollama,host.docker.internal" in Docker; they must resolve to private addresses
SEED_AGENT_ALLOW_HTTP_HOSTS = [
    host.strip().lower() for host in os.environ.get("SEED_AGENT_ALLOW_HTTP_HOSTS", "").split(",") if host.strip()
]
SEED_AGENT_TIMEOUT_SECONDS = int(os.environ.get("SEED_AGENT_TIMEOUT_SECONDS", "300"))
# Seconds the status page reuses what the model server said, so each page view doesn't ask it again; 0 to always ask
SEED_AGENT_STATUS_CACHE_SECONDS = int(os.environ.get("SEED_AGENT_STATUS_CACHE_SECONDS", "30"))
# Answers an organization can stream at once; 0 for no limit
SEED_AGENT_MAX_STREAMS_PER_ORG = int(os.environ.get("SEED_AGENT_MAX_STREAMS_PER_ORG", "3"))


def _agent_usd(name: str) -> float | None:
    """A dollar amount from the environment, or None when it is not set"""
    text = os.environ.get(name, "").strip()
    if not text:
        return None
    try:
        amount = float(text)
    except ValueError:
        amount = -1
    if not 0 <= amount < float("inf"):
        raise ImproperlyConfigured(f"{name} must be a number of US dollars, 0 or more, or empty.")
    return amount


# US dollars all organizations together may spend on the model server each calendar month; empty for no limit. SEED works out
# the spending from the tokens it recorded and these prices per million tokens (embeddings count at the input price)
SEED_AGENT_MONTHLY_BUDGET_USD = _agent_usd("SEED_AGENT_MONTHLY_BUDGET_USD")
SEED_AGENT_INPUT_PRICE_USD = _agent_usd("SEED_AGENT_INPUT_PRICE_USD")
SEED_AGENT_OUTPUT_PRICE_USD = _agent_usd("SEED_AGENT_OUTPUT_PRICE_USD")
if SEED_AGENT_MONTHLY_BUDGET_USD is not None and None in (SEED_AGENT_INPUT_PRICE_USD, SEED_AGENT_OUTPUT_PRICE_USD):
    raise ImproperlyConfigured("SEED_AGENT_MONTHLY_BUDGET_USD needs SEED_AGENT_INPUT_PRICE_USD and SEED_AGENT_OUTPUT_PRICE_USD.")
# Sent as `reasoning_effort` with chat requests when set; "none" stops reasoning models (gemma-4-e4b, ...) from spending the
# token budget on hidden thinking. Leave empty for servers that reject the parameter (OpenAI's non-reasoning models).
SEED_AGENT_REASONING_EFFORT = os.environ.get("SEED_AGENT_REASONING_EFFORT", "")
# Extra reference files (.pdf, .docx, .txt, .md, .json, .csv) that organization owners can add to their agents as defaults, beside the
# ones bundled in seed/agent/defaults
SEED_AGENT_DEFAULT_KNOWLEDGE_DIR = os.environ.get("SEED_AGENT_DEFAULT_KNOWLEDGE_DIR", "")
SEED_AGENT_MAX_UPLOAD_MB = int(os.environ.get("SEED_AGENT_MAX_UPLOAD_MB", "100"))
# Pages read of a PDF, and seconds a Celery worker spends reading one document or reference file
SEED_AGENT_MAX_PDF_PAGES = int(os.environ.get("SEED_AGENT_MAX_PDF_PAGES", "2000"))
SEED_AGENT_INDEX_TIME_LIMIT = int(os.environ.get("SEED_AGENT_INDEX_TIME_LIMIT", "900"))
# With eager Celery (local development, no worker) reading a large manual would hold up the request that asked for it, so a
# thread of the web process reads it instead
SEED_AGENT_THREAD_WHEN_EAGER = yn(os.environ.get("SEED_AGENT_THREAD_WHEN_EAGER", "true"))
# Whether the agent looks up hourly outdoor temperatures for a change-point model of a property's meter data. OpenDSM's
# EEweather finds the nearest NOAA station (GHCNh, public domain) to the property's latitude and longitude, rounded to two
# decimal places, and downloads its observations into its own cache (EEWEATHER_CACHE_URL sets where).
SEED_AGENT_WEATHER_ENABLED = yn(os.environ.get("SEED_AGENT_WEATHER_ENABLED", "true"))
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
