"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Validation of the Salesforce My Domain URL that SEED sends OAuth 2.0 Client Credentials to.

SEED authenticates to Salesforce only through an organization's My Domain (the Client Credentials Flow isn't
supported on the generic login.salesforce.com and test.salesforce.com hosts), so the consumer key and secret are only
ever sent to a host under my.salesforce.com. Every connection path validates the URL here, both when it is saved and
again when connecting.
"""

import re
from urllib.parse import urlsplit

MY_DOMAIN_SUFFIX = ".my.salesforce.com"
SALESFORCE_SUFFIX = ".salesforce.com"

PRODUCTION_EXAMPLE = "https://example.my.salesforce.com"
SANDBOX_EXAMPLE = "https://example--sandbox.sandbox.my.salesforce.com"

# Long enough for any valid My Domain URL (a host has at most two 63-character labels before the suffix)
MAX_MY_DOMAIN_URL_LENGTH = 255

# A DNS label: letters, digits, and hyphens (sandbox names are joined to the My Domain name with "--")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
# The My Domain name, optionally followed by the kind of org (e.g., "sandbox", "develop", or "scratch")
_MY_DOMAIN_HOST = re.compile(rf"{_LABEL}(?:\.{_LABEL})?{re.escape(MY_DOMAIN_SUFFIX)}")
_GENERIC_LOGIN_HOSTS = {"login.salesforce.com", "test.salesforce.com"}


class InvalidMyDomainURLError(ValueError):
    """The value isn't a Salesforce My Domain URL. The message is safe to show to users."""


def _invalid(reason: str) -> InvalidMyDomainURLError:
    return InvalidMyDomainURLError(f"{reason} Enter your Salesforce My Domain URL, such as {PRODUCTION_EXAMPLE} or {SANDBOX_EXAMPLE}.")


def normalize_my_domain_url(value: object) -> str:
    """
    Return the canonical form (https://<host>, lowercase) of a Salesforce My Domain URL, or raise `InvalidMyDomainURLError`.

    Accepts an HTTPS URL with no path (a trailing slash is allowed), or the bare host shown in Salesforce Setup
    (e.g., "example.my.salesforce.com"). Rejects other schemes, embedded credentials, ports, paths, queries, and any
    host that isn't a My Domain host, including the generic login hosts and Lightning Experience URLs.
    """
    if not isinstance(value, str):
        raise _invalid("The Salesforce My Domain URL must be text.")
    value = value.strip()
    if not value:
        raise _invalid("The Salesforce My Domain URL is empty.")
    if len(value) > MAX_MY_DOMAIN_URL_LENGTH:
        raise _invalid("The Salesforce My Domain URL is too long.")
    if any(c.isspace() or not c.isprintable() for c in value):
        raise _invalid("The Salesforce My Domain URL must not contain spaces or control characters.")

    # the bare host shown in Salesforce Setup
    if "://" not in value:
        value = f"https://{value}"

    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise _invalid("The Salesforce My Domain URL is not a valid URL.") from None

    if parts.scheme != "https":
        raise _invalid("The Salesforce My Domain URL must start with https://.")
    if "@" in parts.netloc:
        raise _invalid("The Salesforce My Domain URL must not include a username or password.")
    if port is not None or parts.netloc.endswith(":"):
        raise _invalid("The Salesforce My Domain URL must not include a port.")
    if parts.path not in ("", "/") or parts.query or parts.fragment or value.endswith(("?", "#")):
        raise _invalid("The Salesforce My Domain URL must not include a path, query, or fragment.")

    host = parts.hostname or ""
    if not host.isascii() or host != parts.netloc.lower():
        raise _invalid("The Salesforce My Domain URL has an invalid host.")
    if host in _GENERIC_LOGIN_HOSTS:
        raise _invalid(f"{host} is not supported for the OAuth 2.0 Client Credentials Flow.")
    if host.endswith((".lightning.force.com", ".my.salesforce-setup.com")):
        raise _invalid(f"{host} is a Lightning Experience or Setup URL, not a My Domain URL.")
    if not _MY_DOMAIN_HOST.fullmatch(host):
        raise _invalid(f"{host} is not a Salesforce My Domain host (ending in {MY_DOMAIN_SUFFIX}).")

    return f"https://{host}"


def salesforce_login_domain(my_domain_url: object) -> str:
    """
    Return the `domain` that simple-salesforce authenticates against (it posts to https://<domain>.salesforce.com),
    e.g., "example.my" for https://example.my.salesforce.com. Raises `InvalidMyDomainURLError` for an invalid URL.
    """
    host = normalize_my_domain_url(my_domain_url).removeprefix("https://")
    return host.removesuffix(SALESFORCE_SUFFIX)
