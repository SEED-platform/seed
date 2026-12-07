"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Rate limits for logging in and for requests that email an account. django-axes (configured in settings) also locks out
repeated failed logins for each username and client IP address.
"""

import ipaddress
import math
from functools import wraps

from django.shortcuts import render
from rest_framework.settings import api_settings
from rest_framework.throttling import BaseThrottle, SimpleRateThrottle


def get_client_ip(request):
    """
    Returns the client's IP address, skipping the `REST_FRAMEWORK["NUM_PROXIES"]` proxies in front of SEED. The
    throttles and django-axes (`AXES_CLIENT_IP_CALLABLE`) both use it, so that one setting decides which address to trust.
    IPv6 clients are identified by their /64 network, since one client typically has a whole /64 of addresses to use
    """
    ident = BaseThrottle().get_ident(request)
    try:
        address = ipaddress.ip_address(ident)
    except ValueError:
        return ident
    if isinstance(address, ipaddress.IPv4Address):
        return ident
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network(f"{address}/64", strict=False))


class _ClientIpRateThrottle(SimpleRateThrottle):
    """
    Limits requests for each client IP address, whether or not the user is logged in (unlike `AnonRateThrottle`), at the
    rate set for its scope in `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`. A rate of `None` disables it
    """

    def get_rate(self):
        # Read the setting when the throttle is used, not when the class is defined, so that overriding it works
        return api_settings.DEFAULT_THROTTLE_RATES.get(self.scope)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": get_client_ip(request)}


class LoginRateThrottle(_ClientIpRateThrottle):
    """Login attempts, with a password or a two-factor code"""

    scope = "login"


class AccountEmailRateThrottle(_ClientIpRateThrottle):
    """Requests that email an account, e.g., to reset its password or to create it"""

    scope = "account_email"


def throttle_posts(throttle_class):
    """Applies a throttle to a Django (not DRF) view's POST requests, rendering the page django-axes uses for lockouts"""

    def decorator(view):
        @wraps(view)
        def throttled_view(request, *args, **kwargs):
            throttle = throttle_class()
            if request.method == "POST" and not throttle.allow_request(request, None):
                response = render(request, "landing/too_many_requests.html", status=429)
                if wait := throttle.wait():
                    response["Retry-After"] = str(math.ceil(wait))
                return response
            return view(request, *args, **kwargs)

        return throttled_view

    return decorator
