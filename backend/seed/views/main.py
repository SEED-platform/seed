"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import functools
import logging
import subprocess
import tomllib
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny

from seed.celery_app import app
from seed.context_processors import deployment_config
from seed.decorators import ajax_request
from seed.landing.ui_preference import LEGACY_UI_URL, NEW_UI_URL, prefers_legacy_ui
from seed.lib.superperms.orgs.decorators import has_perm
from seed.utils.api import api_endpoint
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.users import get_js_role

_log = logging.getLogger(__name__)


def angular_js_tests(request):
    """Jasmine JS unit test code covering AngularJS unit tests"""
    debug = settings.DEBUG
    spec_directory = Path(__file__).parent.parent / "static" / "seed" / "tests"
    spec_files = [f.name for f in spec_directory.iterdir() if f.name.endswith(".spec.js")]
    return render(request, "seed/jasmine_tests/AngularJSTests.html", {**locals(), "spec_files": spec_files})


def _get_default_org(user):
    """Gets the default org for a user and returns the id, name, and
    role_level. If no default organization is set for the user, the first
    organization the user has access to is set as default if it exists.

    :param user: the user to get the default org
    :returns: tuple (Organization id, Organization name, OrganizationUser role)
    """
    org = user.default_organization
    # check if user is still in the org, i.e., they weren't removed from their
    # default org or did not have a set org and try to set the first one
    if not org or not user.orgs.exists():
        org = user.orgs.first()
        user.default_organization = org
        user.save()
    if org:
        org_id = org.pk
        org_name = org.name
        ou = user.organizationuser_set.filter(organization=org).first()
        # parent org owner has no role (None) yet has access to the sub-org
        org_user_role = get_js_role(ou.role_level) if ou else ""
        ali_name = ou.access_level_instance.name
        ali_id = ou.access_level_instance.id
        is_ali_root = ou.access_level_instance == ou.organization.root
        is_ali_leaf = ou.access_level_instance.is_leaf()
        settings = ou.settings or {}
        return org_id, org_name, org_user_role, ali_name, ali_id, is_ali_root, is_ali_leaf, ou.id, settings
    else:
        return "", "", "", "", "", "", "", "", {}


@login_required
def home(request):
    """the main view for the app
    Sets in the context for the django template:
    """
    username = f"{request.user.first_name} {request.user.last_name}"
    (
        initial_org_id,
        initial_org_name,
        initial_org_user_role,
        access_level_instance_name,
        access_level_instance_id,
        is_ali_root,
        is_ali_leaf,
        organization_user_id,
        user_settings,
    ) = _get_default_org(request.user)
    debug = settings.DEBUG
    return render(request, "seed/index.html", locals())


@extend_schema(
    responses={
        200: AutoSchemaHelper.schema_factory(
            {
                "active": {"total": "integer", "tasks": ["string"]},
                "reserved": {"total": "integer", "tasks": ["string"]},
                "scheduled": {"total": "integer", "tasks": ["string"]},
                "maxConcurrency": "integer",
            },
            description='If the workers could not be inspected, a task group (or `stats`, instead of `maxConcurrency`) is the string "Error". '
            "`tasks` lists the distinct task names and is omitted when there are none",
        )
    },
)
@api_endpoint
@ajax_request
@has_perm("requires_superuser", False)
@api_view(["GET"])
def celery_queue(request):
    """
    Returns the number of running and queued celery tasks. This action can only be performed by superusers

    Returns::

        {
            'active': {'total': n, 'tasks': []}, // Tasks that are currently being executed
            'reserved': {'total': n, 'tasks': []}, // Tasks waiting to be executed
            'scheduled': {'total': n, 'tasks': []}, // Tasks reserved by the worker when they have an eta or countdown
            'maxConcurrency': The maximum number of active tasks
        }
    """
    celery_tasks = app.control.inspect()
    results = {}

    methods = ("active", "reserved", "scheduled", "stats")
    for method in methods:
        result = getattr(celery_tasks, method)()
        if result is None or "error" in result:
            results[method] = "Error"
            continue
        for response in result.values():
            if method == "stats":
                results["maxConcurrency"] = response["pool"]["max-concurrency"]
            elif response is not None:
                total = len(response)
                results[method] = {"total": total}
                if total > 0:
                    results[method]["tasks"] = list({t["name"] for t in response})
            else:
                results[method] = {"total": 0}

    return JsonResponse(results)


@extend_schema(
    responses={
        200: AutoSchemaHelper.schema_factory(
            {
                "status": "string",
                "postgres": "string",
                "celery": "string",
                "redis": "string",
            },
            example={
                "status": "healthy",
                "postgres": "success",
                "celery": "success",
                "redis": "success",
            },
        ),
        418: AutoSchemaHelper.schema_factory(
            {
                "status": "string",
                "postgres": "string",
                "celery": "string",
                "redis": "string",
            },
            example={
                "status": "unhealthy",
                "postgres": "success",
                "celery": "error",
                "redis": "success",
            },
        ),
    },
)
@api_view(["GET"])
@permission_classes([AllowAny])
@ajax_request
def health_check(request):
    """
    Perform a health check without requiring authentication
    """
    try:
        postgres_status = connection.ensure_connection() is None
    except Exception:
        postgres_status = False

    try:
        ping_result = app.control.inspect().ping() or {}
        first_ping = next(iter(ping_result.values()), None)
        celery_status = first_ping is not None and first_ping.get("ok") == "pong"
    except Exception:
        celery_status = False

    try:
        redis_status = "redis-ping" not in cache
    except Exception:
        redis_status = False

    success = postgres_status and celery_status and redis_status

    return JsonResponse(
        {
            "status": "healthy" if success else "unhealthy",
            "postgres": "success" if postgres_status else "error",
            "celery": "success" if celery_status else "error",
            "redis": "success" if redis_status else "error",
        },
        status=(200 if success else 418),
    )


@extend_schema(
    responses={
        200: AutoSchemaHelper.schema_factory(
            {
                "allow_signup": "boolean",
                "branding": {
                    "logo_url": "string",
                    "home_hero_image_url": "string",
                    "home_heading": "string",
                    "home_text": "string",
                    "login_heading": "string",
                    "login_text": "string",
                    "home_content_mode": "string",
                },
                "hidden_navigation": ["string"],
                "integrations": {"salesforce": "boolean", "better": "boolean"},
            }
        )
    },
)
@api_view(["GET"])
@permission_classes([AllowAny])
@ajax_request
def config(request):
    """
    Returns readonly django settings without requiring authentication
    """

    return {
        "allow_signup": settings.INCLUDE_ACCT_REG,
        **deployment_config(),
    }


@functools.cache
def seed_version() -> str:
    with (Path(__file__).resolve().parents[2] / "pyproject.toml").open("rb") as pyproject:
        return tomllib.load(pyproject)["project"]["version"]


@extend_schema(responses={200: AutoSchemaHelper.schema_factory({"version": "string", "sha": "string"})})
@api_endpoint
@ajax_request
@api_view(["GET"])
def version(request):
    """
    Returns the SEED version and current git sha
    """
    sha = subprocess.check_output(["git", "rev-parse", "--short=9", "HEAD"]).strip()

    return JsonResponse({"version": seed_version(), "sha": sha.decode("utf-8")})


def _redirect_error(request, http_error):
    # Only the legacy UI shows the error; the new UI opens its dashboard, as it does for its own unknown pages.
    # Errors under the new UI's URL (e.g., it hasn't been built) go to the legacy UI, since redirecting back would loop.
    if prefers_legacy_ui(request) or request.path_info.startswith(NEW_UI_URL.rstrip("/")):
        return redirect(f"{LEGACY_UI_URL}#?http_error={http_error}")
    return redirect(NEW_UI_URL)


def error404(request, exception):
    if "/api/" in request.path:
        return JsonResponse(
            {
                "status": "error",
                "message": "Endpoint could not be found",
            },
            status=status.HTTP_404_NOT_FOUND,
        )
    else:
        return _redirect_error(request, 404)


def error410(request):
    if "/api/" in request.path:
        return JsonResponse(
            {
                "status": "error",
                "message": "Deprecated API endpoint",
            },
            status=status.HTTP_410_GONE,
        )
    else:
        return _redirect_error(request, 410)


def error500(request):
    if "/api/" in request.path:
        return JsonResponse(
            {
                "status": "error",
                "message": "Internal server error",
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    else:
        return _redirect_error(request, 500)
