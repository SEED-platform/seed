"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Which UI a browser opens by default: the new (Angular) UI, unless it switched to the legacy (AngularJS) UI.
The choice is in a cookie, not localStorage, so that the server can redirect before any page loads.
This is temporary: delete it along with the legacy UI.
"""

from django.conf import settings
from django.http import HttpResponseRedirect

LEGACY_UI_URL = "/app/"
NEW_UI_URL = "/ng-app/"

UI_COOKIE = "seed_ui"
UI_COOKIE_AGE = 60 * 60 * 24 * 365


def prefers_legacy_ui(request):
    return request.COOKIES.get(UI_COOKIE) == "legacy"


def switch_ui(request, ui):
    """Open the given UI ("legacy" or "new"), and make it this browser's default"""
    if ui == "legacy":
        response = HttpResponseRedirect(LEGACY_UI_URL)
        response.set_cookie(
            UI_COOKIE, "legacy", max_age=UI_COOKIE_AGE, secure=settings.SESSION_COOKIE_SECURE, httponly=True, samesite="Lax"
        )
    else:
        response = HttpResponseRedirect(NEW_UI_URL)
        response.delete_cookie(UI_COOKIE, samesite="Lax")
    return response
