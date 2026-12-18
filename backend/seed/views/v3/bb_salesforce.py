"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging

import requests
from django.conf import settings
from django.contrib.sites.models import Site
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from requests.models import PreparedRequest
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from simple_salesforce import format_soql

from seed.decorators import ajax_request, get_bb_salesforce_config
from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.permissions import get_org_id
from seed.models import AccessLevelInstance, Goal
from seed.utils.api import OrgMixin, api_endpoint
from seed.utils.api_schema import AutoSchemaHelper, extend_schema_org_query_param
from seed.utils.cache import get_cache_raw, set_cache_raw
from seed.utils.encrypt import decrypt_secret

logger = logging.getLogger(__name__)

REDIRECT_URI_ENDING = "/app/#/salesforce_login"


def _get_redirect_uri_ending():
    """Callback path for the Salesforce OAuth flow, defaulting to the legacy UI.

    Deployments that prefer the Angular UI set SALESFORCE_REDIRECT_URI_ENDING to
    "/ng-app/salesforce-login". Whatever this returns must be registered as a callback
    URL on the Salesforce external client app, and must be identical for the authorize
    request and the token exchange.
    """
    ending = getattr(settings, "SALESFORCE_REDIRECT_URI_ENDING", None)
    if not ending:
        return REDIRECT_URI_ENDING

    ending = ending.strip()

    # This setting is intended to be a path appended to the site domain, not a full URL.
    if "://" in ending:
        logger.error("SALESFORCE_REDIRECT_URI_ENDING must be a path (e.g. /ng-app/salesforce-login); falling back to legacy UI")
        return REDIRECT_URI_ENDING

    if not ending.startswith("/"):
        ending = f"/{ending}"

    return ending


def _get_redirect_uri():
    """Get the redirect URI, falling back to localhost if no site is configured."""
    try:
        current_site = Site.objects.get_current()
        if current_site and current_site.domain:
            # Check if domain contains 'example.com' (misconfigured)
            if "example.com" in current_site.domain:
                return "https://127.0.0.1:8000"
            # check if raw AWS domain
            elif "us-east-1.elb.amazonaws.com" in current_site.domain:
                # TODO - TEMPORARY
                # will need to use ENV VAR to define the domain name b/c right now
                # it's coming in as the raw AWS domain
                # right now assume we are on dev1
                return "https://dev1.seed-platform.org"
            else:
                return f"https://{current_site.domain}"
        else:
            return "https://127.0.0.1:8000"
    except Exception:
        return "https://127.0.0.1:8000"


def _get_pkce(bb_salesforce_config):
    """Return a (code_verifier, code_challenge) pair from the Salesforce PKCE generator, or None if it fails"""
    try:
        response = requests.get(f"{bb_salesforce_config.salesforce_url}/oauth2/pkce/generator", allow_redirects=False, timeout=10)
        response.raise_for_status()
        pkce = response.json()
        return pkce["code_verifier"], pkce["code_challenge"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        logger.warning(f"Could not get a PKCE pair from the BB Salesforce PKCE generator: {type(e).__name__}")
        return None


def _status_response(**fields):
    return AutoSchemaHelper.schema_factory({"status": "string", **fields})


@extend_schema_org_query_param
class BBSalesforceViewSet(viewsets.ViewSet, OrgMixin):
    """
    If the organization has no complete, valid BB Salesforce connection (an https://<instance>.salesforce.com/services
    URL, a client ID, and a client secret), the response is HTTP 200 with `{"status": "error", "valid": false, "response": "<reason>"}` instead.
    """

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not settings.SEED_SALESFORCE_ENABLED:
            raise PermissionDenied("Salesforce is disabled on this deployment")

    @extend_schema(responses={200: _status_response(url="string")})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @get_bb_salesforce_config
    @action(detail=False, methods=["GET"])
    def login_url(self, request, bb_salesforce_config):
        # we are going to need the code_verifier when the user has logged in and wants a token

        org_id = get_org_id(request)

        pkce = _get_pkce(bb_salesforce_config)
        if pkce is None:
            return JsonResponse(
                {"status": "error", "response": "Could not reach Salesforce. Double check the Salesforce login URL."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        code_verifier, code_challenge = pkce
        set_cache_raw(f"code_verifier_{org_id}", code_verifier)

        redirect_uri = _get_redirect_uri()  # Get the redirect URI dynamically
        if "us-east-1.elb.amazonaws.com" in redirect_uri:
            # TODO: TEMPORARY
            # will need to use ENV VAR to define the domain name b/c right now
            # it's coming in as the raw AWS domain
            redirect_uri = "https://dev1.seed-platform.org"
        logger.warning(f"BB SALESFORCE REDIRECT URI: {redirect_uri + _get_redirect_uri_ending()}")

        request = PreparedRequest()
        request.prepare_url(
            url=f"{bb_salesforce_config.salesforce_url}/oauth2/authorize",
            params={
                "client_id": bb_salesforce_config.client_id,
                "redirect_uri": redirect_uri + _get_redirect_uri_ending(),
                "response_type": "code",
                "code_challenge": code_challenge,
            },
        )

        return JsonResponse({"status": "success", "url": request.url}, status=status.HTTP_200_OK)

    @extend_schema(responses={200: _status_response(response="string")})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @get_bb_salesforce_config
    @action(detail=False, methods=["GET"])
    def logout(self, request, bb_salesforce_config):
        org_id = get_org_id(request)
        # delete access_token
        set_cache_raw(f"access_token_{org_id}", None)

        return JsonResponse({"status": "success", "response": "access token deleted"}, status=status.HTTP_200_OK)

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_string_field("code", required=True, description="code received from calling url given by /login_url"),
        ],
        responses={200: _status_response(response="string")},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @get_bb_salesforce_config
    @action(detail=False, methods=["GET"])
    def get_token(self, request, bb_salesforce_config):
        org_id = get_org_id(request)
        # get the cached code validator
        code = request.query_params.get("code")
        code_verifier = get_cache_raw(f"code_verifier_{org_id}")

        redirect_uri = _get_redirect_uri()  # Get the redirect URI dynamically

        client_secret = decrypt_secret(bb_salesforce_config.client_secret, context=f"organization {org_id} BB Salesforce client_secret")
        if not client_secret:
            return JsonResponse(
                {
                    "status": "error",
                    "response": "The Portfolio Salesforce client secret can't be decrypted. Re-enter it on the Org Settings page.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # request a token
        response = requests.post(
            f"{bb_salesforce_config.salesforce_url}/oauth2/token",
            params={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": bb_salesforce_config.client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri + _get_redirect_uri_ending(),
                "code_verifier": code_verifier,
            },
            headers={"accept": "application/json"},
            allow_redirects=False,
            timeout=300,
        )

        if response.status_code != 200:
            return JsonResponse({"status": "error", "response": response.json()}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # save access_token
        access_token = response.json()["access_token"]
        set_cache_raw(f"access_token_{org_id}", access_token, 60 * 60 * 24)

        return JsonResponse({"status": "success", "response": "access token created"}, status=status.HTTP_200_OK)

    @extend_schema(responses={200: _status_response(valid="boolean", message="string")})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @action(detail=False, methods=["GET"])
    @get_bb_salesforce_config
    def verify_token(self, request, bb_salesforce_config):
        org_id = get_org_id(request)
        access_token = get_cache_raw(f"access_token_{org_id}")

        # check if you ever had a token
        if access_token is None:
            return JsonResponse({"status": "success", "valid": False, "message": "No existing token"}, status=status.HTTP_200_OK)

        # check the token is still valid
        response = requests.get(
            f"{bb_salesforce_config.salesforce_url}/oauth2/userinfo",
            params={
                "access_token": access_token,
                "format": "json",
            },
            headers={"accept": "application/json"},
            allow_redirects=False,
            timeout=300,
        )

        if response.status_code == 200:
            return JsonResponse({"status": "success", "valid": True, "message": "Token is Valid"}, status=status.HTTP_200_OK)

        return JsonResponse({"status": "success", "valid": False, "message": "access token is not valid"}, status=status.HTTP_200_OK)

    @extend_schema(
        responses={200: _status_response(results=[{"id": "string", "name": "string", "goals": [{"id": "string", "name": "string"}]}])}
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @get_bb_salesforce_config
    @action(detail=False, methods=["GET"])
    def partners(self, request, bb_salesforce_config):
        org_id = get_org_id(request)
        access_token = get_cache_raw(f"access_token_{org_id}")

        # check the token is still valid
        response = requests.get(
            f"{bb_salesforce_config.salesforce_url}/data/v64.0/query?",
            params={
                "q": "SELECT Id,  Name, (SELECT Id, Name FROM Goals__r) FROM Account",
            },
            headers={"Authorization": f"Bearer {access_token}"},
            allow_redirects=False,
            timeout=300,
        )

        return JsonResponse(
            {
                "status": "success",
                "results": [
                    {
                        "id": partner["Id"],
                        "name": partner["Name"],
                        "goals": []
                        if partner["Goals__r"] is None
                        else [
                            {
                                "id": goal["Id"],
                                "name": goal["Name"],
                            }
                            for goal in partner["Goals__r"]["records"]
                        ],
                    }
                    for partner in response.json()["records"]
                ],
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        parameters=[AutoSchemaHelper.query_integer_field("goal_id", True, "Goal ID")],
        responses={200: _status_response(results=[{"id": "string", "name": "string"}])},
    )
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
            has_perm("requires_member"),
        ]
    )
    @get_bb_salesforce_config
    @action(detail=False, methods=["GET"])
    def annual_report(self, request, bb_salesforce_config):
        org_id = get_org_id(request)
        access_level_instance = AccessLevelInstance.objects.get(pk=request.access_level_instance_id)

        # get goal
        try:
            goal = Goal.objects.get(
                pk=request.query_params.get("goal_id"),
                organization=org_id,
                access_level_instance__lft__gte=access_level_instance.lft,
                access_level_instance__rgt__lte=access_level_instance.rgt,
            )
        except Goal.DoesNotExist:
            return JsonResponse({"status": "error", "message": "No such resource."})

        # ensure salesforce goal is attached
        salesforce_goal_id = goal.salesforce_goal_id
        if salesforce_goal_id is None:
            return JsonResponse({"status": "error", "message": "No attached salesforce goal."})

        # get annual reports
        access_token = get_cache_raw(f"access_token_{org_id}")
        response = requests.get(
            f"{bb_salesforce_config.salesforce_url}/data/v64.0/query?",
            params={
                # `salesforce_goal_id` is user-editable, so it's quoted and escaped
                "q": format_soql("SELECT Id,  Name FROM Annual_Report__c WHERE BB_Goal__c = {}", salesforce_goal_id),
            },
            headers={"Authorization": f"Bearer {access_token}"},
            allow_redirects=False,
            timeout=300,
        )

        return JsonResponse(
            {
                "status": "success",
                "results": [{"id": annual_report["Id"], "name": annual_report["Name"]} for annual_report in response.json()["records"]],
            },
            status=status.HTTP_200_OK,
        )
