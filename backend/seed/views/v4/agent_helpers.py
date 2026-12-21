"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

What the SEED Agent's two viewsets share.
"""

from collections.abc import Mapping
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from rest_framework import status

from seed.models import OrganizationAgent


def error(message: str, code: int = status.HTTP_400_BAD_REQUEST) -> JsonResponse:
    return JsonResponse({"status": "error", "message": message}, status=code)


def disabled() -> JsonResponse:
    return error("The SEED Agent is not enabled on this server.", status.HTTP_404_NOT_FOUND)


def body_of(request) -> Mapping:
    """The request's JSON object or form, or an empty one for any other body (a list, say), so a wrong body is a 400, not a 500"""
    return request.data if isinstance(request.data, Mapping) else {}


def requires_agent(*, organization: bool = False, feature: str = ""):
    """
    Answers 404 when the server has no agent, or with `organization` when the request's organization has it switched off,
    or with `feature` (one of OrganizationAgent.FEATURES) when its owner switched that part off. Goes under the permission
    decorators, so that a user without permission hears that first.
    """

    def decorator(view):
        @wraps(view)
        def wrapped(self, request, *args, **kwargs):
            if not settings.SEED_AGENT_ENABLED:
                return disabled()
            if organization or feature:
                agent_of = self.get_organization(request, return_obj=True)
                if not OrganizationAgent.is_available(agent_of):
                    return disabled()
                if feature and not getattr(OrganizationAgent.for_organization(agent_of), feature):
                    return error("This part of the SEED Agent is switched off for the organization.", status.HTTP_404_NOT_FOUND)
            return view(self, request, *args, **kwargs)

        return wrapped

    return decorator
