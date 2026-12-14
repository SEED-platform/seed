"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import datetime as dt
import json
import logging
import re
import time
from typing import Any, cast

import requests
from django.conf import settings
from django.utils import timezone
from django.utils.timezone import get_current_timezone
from django_celery_beat.models import CrontabSchedule, PeriodicTask
from seed_salesforce.salesforce_client import SalesforceClient
from simple_salesforce.exceptions import SalesforceAuthenticationFailed

from seed.models import Organization, PropertyView
from seed.models import StatusLabel as Label
from seed.models.columns import Column
from seed.models.goals import is_salesforce_id
from seed.models.salesforce_configs import SalesforceConfig
from seed.models.salesforce_mappings import SalesforceMapping
from seed.serializers.properties import PropertyViewSerializer
from seed.utils.encrypt import decrypt_secret
from seed.utils.salesforce_domain import InvalidMyDomainURLError, normalize_my_domain_url, salesforce_login_domain

logger = logging.getLogger(__name__)

AUTO_SYNC_NAME = "salesforce_sync_org-"

DEPLOYMENT_DISABLED_MESSAGE = "Salesforce is disabled on this deployment"

# The connection parameters (as `retrieve_connection_params` returns them), with their names in Salesforce terms
CREDENTIAL_NAMES = {
    "my_domain_url": "My Domain URL",
    "consumer_key": "consumer key",
    "consumer_secret": "consumer secret",
}
CREDENTIALS_NOT_CONFIGURED_MESSAGE = (
    "Salesforce credentials are not configured. Configure your Salesforce External Client App for the OAuth 2.0 Client "
    "Credentials Flow and enter its My Domain URL, consumer key, and consumer secret in Organization Settings."
)

# Sanitized explanations of the OAuth errors that Salesforce's token endpoint returns
_OAUTH_ERROR_MESSAGES = {
    "invalid_client_id": "Salesforce did not recognize the consumer key. Check the consumer key of your External Client App.",
    "invalid_client": (
        "Salesforce rejected the consumer key or consumer secret. Check the consumer key and consumer secret of your External "
        "Client App, and enter the secret again if it was rotated."
    ),
    "invalid_grant": (
        "Salesforce refused the client credentials. Check that your External Client App enables the Client Credentials Flow "
        "and has a Run As (execution) user who is active and has API access."
    ),
    "unsupported_grant_type": (
        "Salesforce did not accept the client credentials grant. Check that your External Client App enables the Client "
        "Credentials Flow and that the My Domain URL is correct."
    ),
    # raised by `_ReauthenticationLimit`, not Salesforce
    "access_token_rejected": (
        "Salesforce rejected a new access token as soon as it was issued. Check the session settings of the External Client "
        "App and its Run As (execution) user, such as IP restrictions or sessions locked to the IP address that started them."
    ),
}
# What an OAuth error code (e.g., "invalid_client") and error description from Salesforce look like. Other values
# aren't shown, since the content of an unexpected response is unknown.
_OAUTH_ERROR_CODE = re.compile(r"[a-z_]{1,64}")
_OAUTH_ERROR_DESCRIPTION = re.compile(r"[\w .,:'()/-]{1,200}")

# The shortest time between authentications after the first one (see `_ReauthenticationLimit`)
MIN_REAUTHENTICATION_INTERVAL = 60  # seconds


class SalesforceConnectionError(Exception):
    """Why SEED could not connect to Salesforce. The message is sanitized and safe to show to users."""


class _ReauthenticationLimit:
    """
    Wraps the login of a simple-salesforce client so that it authenticates again (when Salesforce reports that the access
    token expired) at most once per `MIN_REAUTHENTICATION_INTERVAL`. In simple-salesforce 1.12.11, record reads and writes
    (SFType methods) retry with a new token without a limit (their retry doesn't pass on the retry count), so a Salesforce
    org that rejects every new token would otherwise get hundreds of token requests per call, until Python's recursion
    limit. An access token that really expired is good for much longer than the interval.
    """

    def __init__(self, login):
        self._login = login
        self._last_authenticated = None

    def __call__(self) -> tuple[str, str]:
        now = time.monotonic()
        if self._last_authenticated is not None and now - self._last_authenticated < MIN_REAUTHENTICATION_INTERVAL:
            raise SalesforceAuthenticationFailed("access_token_rejected", None)
        self._last_authenticated = now
        return self._login()


def _authentication_failed_message(error: SalesforceAuthenticationFailed, my_domain_url: str | None = None) -> str:
    code = error.code
    if isinstance(code, int):
        # the token endpoint returned something other than an OAuth error (e.g., an outage page)
        if code == 429 or code >= 500:
            return f"Salesforce is unavailable (HTTP {code}). Try again later."
        check = f"Check that {my_domain_url} is your My Domain URL." if my_domain_url else "Check the My Domain URL."
        return f"Salesforce returned an unexpected response (HTTP {code}). {check}"

    code = code if isinstance(code, str) and _OAUTH_ERROR_CODE.fullmatch(code) else None
    message = _OAUTH_ERROR_MESSAGES.get(code or "", "Salesforce rejected the authentication request.")
    details = [code] if code else []
    description = error.auth_message
    if isinstance(description, str) and _OAUTH_ERROR_DESCRIPTION.fullmatch(description):
        details.append(description)
    return f"{message} (Salesforce error: {': '.join(details)})" if details else message


def _exception_chain(error: BaseException):
    """The exception, and the exceptions that caused it (seed-salesforce wraps some errors of simple-salesforce)"""
    seen = set()
    link: BaseException | None = error
    while link is not None and id(link) not in seen:
        seen.add(id(link))
        yield link
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)


def _salesforce_error_text(error: BaseException) -> str:
    """
    Describe an error raised by the Salesforce client during a sync. A failed authentication (simple-salesforce
    authenticates again when the access token expires) or connection is sanitized like in `connect`, since its message
    can hold an arbitrary response from the token endpoint.
    """
    for link in _exception_chain(error):
        if isinstance(link, SalesforceAuthenticationFailed):
            return _authentication_failed_message(link)
        if isinstance(link, requests.Timeout):
            return "Salesforce did not respond. Try again later."
        if isinstance(link, requests.RequestException):
            return f"Could not connect to Salesforce ({type(link).__name__}). Try again later."
    return str(error)


def refuse_redirects(session):
    """Salesforce's APIs don't redirect, so don't follow a redirect to another host"""
    session.max_redirects = 0


def connect(params) -> SalesforceClient:
    """
    Authenticate to Salesforce with the OAuth 2.0 Client Credentials Flow and return the client, or raise a
    `SalesforceConnectionError`. `params` are the connection parameters that `retrieve_connection_params` returns.

    No request is made unless the My Domain URL, consumer key, and consumer secret are all present and the URL is a
    valid My Domain URL, the only host that the credentials are sent to. simple-salesforce uses the instance URL from
    the token response for API requests, and authenticates again when the access token expires (at most once per
    `MIN_REAUTHENTICATION_INTERVAL`).
    """
    if not settings.SEED_SALESFORCE_ENABLED:
        raise SalesforceConnectionError(DEPLOYMENT_DISABLED_MESSAGE)

    params = params or {}
    my_domain_url = domain = ""
    if params.get("my_domain_url"):
        try:
            my_domain_url = normalize_my_domain_url(params["my_domain_url"])
            domain = salesforce_login_domain(my_domain_url)
        except InvalidMyDomainURLError as e:
            raise SalesforceConnectionError(f"Invalid Salesforce My Domain URL. {e}") from None

    missing = [name for key, name in CREDENTIAL_NAMES.items() if not params.get(key)]
    if missing:
        raise SalesforceConnectionError(f"{CREDENTIALS_NOT_CONFIGURED_MESSAGE} Missing: {', '.join(missing)}.")

    # Failures are logged without tracebacks or upstream messages: frames of the login hold the consumer secret, and
    # error reporting (e.g., Sentry) captures frame locals
    try:
        client = SalesforceClient(
            connection_params={"consumer_key": params["consumer_key"], "consumer_secret": params["consumer_secret"], "domain": domain}
        )
    except SalesforceAuthenticationFailed as e:
        code = e.code if isinstance(e.code, int) or (isinstance(e.code, str) and _OAUTH_ERROR_CODE.fullmatch(e.code)) else None
        logger.warning("Salesforce authentication to %s failed (code=%s)", my_domain_url, code)
        raise SalesforceConnectionError(_authentication_failed_message(e, my_domain_url)) from None
    except requests.Timeout:
        logger.warning("Salesforce authentication to %s timed out", my_domain_url)
        raise SalesforceConnectionError(f"Salesforce at {my_domain_url} did not respond. Try again later.") from None
    except requests.RequestException as e:
        logger.warning("Salesforce authentication to %s failed (%s)", my_domain_url, type(e).__name__)
        raise SalesforceConnectionError(
            f"Could not connect to Salesforce at {my_domain_url}. Check that it is your My Domain URL, or try again later."
        ) from None
    except Exception as e:
        logger.warning("Salesforce authentication to %s failed unexpectedly (%s)", my_domain_url, type(e).__name__)
        raise SalesforceConnectionError(f"Could not connect to Salesforce at {my_domain_url} ({type(e).__name__}).") from None

    refuse_redirects(client.session)
    # simple-salesforce authenticates again by calling its login partial (a private attribute, typed as that partial)
    connection = client.connection
    connection._salesforce_login_partial = cast(Any, _ReauthenticationLimit(connection._salesforce_login_partial))
    return client


def check_salesforce_connection(params):
    """
    Connect to Salesforce with connection parameters (see `retrieve_connection_params`), returning a tuple of whether
    it succeeded, a sanitized error message (or None), and the client (or None)
    """
    try:
        client = connect(params)
    except SalesforceConnectionError as e:
        return False, str(e), None
    return True, None, client


def check_salesforce_enabled(org_id):
    """check that salesforce process is enabled before syncing"""
    if not settings.SEED_SALESFORCE_ENABLED:
        return False
    enabled = False
    org = Organization.objects.get(pk=org_id)
    if org.salesforce_enabled:
        enabled = True
    return enabled


def schedule_sync(data, org_id):
    timezone = data.get("timezone", get_current_timezone())

    if "update_at_hour" in data and "update_at_minute" in data:
        # create crontab schedule
        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=data["update_at_minute"],
            hour=data["update_at_hour"],
            day_of_week="*",
            day_of_month="*",
            month_of_year="*",
            timezone=timezone,
        )

        # then schedule task (create/update with new crontab)
        tasks = PeriodicTask.objects.filter(name=AUTO_SYNC_NAME + str(org_id))
        if not tasks:
            PeriodicTask.objects.create(
                crontab=schedule, name=AUTO_SYNC_NAME + str(org_id), task="seed.tasks.sync_salesforce", args=json.dumps([org_id])
            )
        else:
            task = tasks.first()
            # update crontab (if changed)
            task.crontab = schedule
            task.save()

            # Cleanup orphaned/unused crontab schedules
            CrontabSchedule.objects.exclude(id__in=PeriodicTask.objects.values_list("crontab_id", flat=True)).delete()


def toggle_salesforce_sync(salesforce_enabled, org_id):
    """when salesforce_enabled value is toggled, also toggle the auto sync
    task status if it exists
    """
    tasks = PeriodicTask.objects.filter(name=AUTO_SYNC_NAME + str(org_id))
    if tasks:
        task = tasks.first()
        task.enabled = bool(salesforce_enabled and settings.SEED_SALESFORCE_ENABLED)
        task.save()


def retrieve_connection_params(org_id):
    """
    Return the Salesforce connection parameters of an organization (empty if it has no Salesforce configuration):
    its My Domain URL, consumer key, and decrypted consumer secret. A secret that can't be decrypted is returned as ""
    (with a warning), so that it counts as not configured and no authentication is attempted with it.
    """
    config = SalesforceConfig.objects.filter(organization_id=org_id).first()
    if config is None:
        return {}

    return {
        "my_domain_url": config.my_domain_url or "",
        "consumer_key": config.consumer_key or "",
        "consumer_secret": decrypt_secret(config.consumer_secret, context=f"organization {org_id} Salesforce consumer_secret"),
    }


def credentials_configured(params):
    """Whether connection parameters (see `retrieve_connection_params`) include every credential"""
    return bool(params) and all(params.get(key) for key in CREDENTIAL_NAMES)


def _get_label_names(labels_arr):
    """
    Return a list of the label names associated with a property_view
    """

    labels = []
    if labels_arr:
        labels = list(Label.objects.filter(pk__in=labels_arr).values_list("name", flat=True))

    return labels


def _get_property_view(property_id, org_id):
    """
    Return the property view

    :param property_id: id, The property view ID
    :param org_id: id, the organization ID
    :return:
    """
    try:
        property_view = PropertyView.objects.select_related("property", "cycle", "state").get(
            id=property_id, property__organization_id=org_id
        )

        result = {"status": "success", "property_view": property_view}
    except PropertyView.DoesNotExist:
        result = {"status": "error", "message": f"property view with id {property_id} does not exist"}
    return result


def update_salesforce_property(org_id, property_id, salesforce_client=None, config=None, mappings=None):
    """Sync a specific SEED property record with Salesforce"""
    if mappings is None:
        mappings = {}
    status = False
    message = None
    params = {}

    if not settings.SEED_SALESFORCE_ENABLED:
        return status, DEPLOYMENT_DISABLED_MESSAGE

    """ INITIALIZATION """
    # if client is initialized, use it, otherwise initialize it
    if salesforce_client is None:
        connection_status, message, salesforce_client = check_salesforce_connection(retrieve_connection_params(org_id))
        if not connection_status:
            # connection failed
            return connection_status, message

    # get salesforce config object
    if config is None:
        try:
            config = SalesforceConfig.objects.get(organization_id=org_id)
        except Exception:
            message = "No Salesforce configs found. Configure Salesforce on the organization settings page"
            return status, message

    # retrieve mappings if not initialized
    if len(mappings) == 0:
        mappings = SalesforceMapping.objects.filter(organization_id=org_id)

    # get property view
    result = _get_property_view(property_id, org_id)
    if result.get("status", None) == "error":
        message = "Cannot retrieve property view details for: " + str(property_id)
        return status, message

    property_view = result.pop("property_view")
    result.update(PropertyViewSerializer(property_view).data)
    label_names = _get_label_names(result["labels"])
    result["label_names"] = label_names

    # check if indication label is applied (used for manual sync on inventory detail page)
    if not config.indication_label_id or config.indication_label_id not in result["labels"]:
        message = (
            "Cannot update Property "
            + str(property_id)
            + ": missing indication \
                   label for Salesforce sync. Apply the label to this property and try again."
        )
        return status, message

    # flatten state / extra_data
    flat_state = {}
    for key, val in result["state"].items():
        if key == "extra_data":
            for key1, val1 in val.items():
                flat_state[key1] = val1
        else:
            flat_state[key] = val

    """ VALIDATE FIELDS """
    # check a few required fields
    if not config.seed_benchmark_id_column_id:
        message = "No SEED Benchmark ID Field configured. Configure the Salesforce functionality on the organization settings page."
        return status, message

    if not config.compliance_label_id:
        message = "No Compliance Label configured. Configure the Salesforce functionality on the organization settings page."
        return status, message

    """ RETRIEVE BENCHMARK ID """
    # grab the benchmark ID from the record
    benchmark_id_colname = Column.objects.get(pk=config.seed_benchmark_id_column_id)

    # we don't know if this will be in extra_data or canonical fields
    benchmark_id = None
    if benchmark_id_colname.display_name is not None and benchmark_id_colname.display_name != "":
        if benchmark_id_colname.display_name in flat_state:
            benchmark_id = flat_state[benchmark_id_colname.display_name]
    elif benchmark_id_colname.column_name in flat_state:
        benchmark_id = flat_state[benchmark_id_colname.column_name]

    if not benchmark_id:
        message = f"SEED Unique Benchmark ID Column data on property {property_view.id} is undefined. Update your property record with this information."
        return status, message

    """ CONTACT/ACCOUNT CREATION """
    # if we want to try to make a contact, we at least need contact email and account name on the Salesforce side
    # PROCESS: check if email exists in SF, if so retrieve that contact
    # if it doesn't: first try to get Account as specified in Account Name column. If there's nothing in that column,
    # or if it is invalid, use the provided default account name. if that's not provided either, error out.
    # NOTE: skipping this if not configured (not erroring out)
    if (
        config.contact_email_column_id
        and config.benchmark_contact_fieldname
        and (config.account_name_column_id or config.default_contact_account_name)
    ):
        fields = {"email": config.contact_email_column_id, "contact_name": config.contact_name_column_id}

        # do we have an account_name column specified?
        if config.account_name_column_id:
            fields["account_name"] = config.account_name_column_id

        # retrieve data
        contact_info = {}
        for key, val in fields.items():
            colname = Column.objects.get(pk=val)
            contact_info[key] = ""
            if colname.display_name and colname.display_name in flat_state:
                contact_info[key] = flat_state[colname.display_name]
                if not contact_info[key] and key != "account_name":
                    # validate that field is not blank
                    message = f"SEED {colname.display_name} Column on property {property_view.id} is undefined. \
                                This information is needed for Salesforce Contact creation. Update your property record with \
                                this information or clear out the contact creation Salesforce functionality on your \
                                organization settings page."
                    return status, message
            elif colname.column_name in flat_state:
                contact_info[key] = flat_state[colname.column_name]
                if not contact_info[key] and key != "account_name":
                    # validate that field is not blank
                    message = f"SEED {colname.column_name} Column on property {property_view.id} is undefined. \
                                This information is needed for Salesforce Contact creation. Update your property record with \
                                this information or clear out the contact creation Salesforce functionality on your \
                                organization settings page."
                    return status, message
        try:
            contact_record = salesforce_client.find_contact_by_email(contact_info["email"])
        except Exception as e:
            message = f"Error retrieving Salesforce Contact by email for property {property_view.id}: {_salesforce_error_text(e)}"
            return status, message

        if not contact_record:
            # Create Account first, then Contact (Salesforce Requirement)
            try:
                account_name = None
                if "account_name" in contact_info:
                    # validate account name
                    if valid_name(contact_info["account_name"]):
                        account_name = contact_info["account_name"]
                    elif config.default_contact_account_name:
                        # use default
                        account_name = config.default_contact_account_name
                elif config.default_contact_account_name:
                    account_name = config.default_contact_account_name
                if account_name is None:
                    # error, no valid account name
                    message = f"No contact account name specified in SEED or default contact account name given \
                            for SEED property {property_view.id}. This information is needed to create a \
                            Salesforce Contact. Update the property record or enter a default account name on \
                            the organization settings page."
                    return status, message

                account_record = salesforce_client.find_account_by_name(account_name)
            except Exception as e:
                message = f"Error retrieving Salesforce Account '{account_name}' by name for property {property_view.id}: {_salesforce_error_text(e)}"
                return status, message
            if not account_record:
                # create account
                a_details = {}
                if config.account_rec_type:
                    a_details["RecordTypeId"] = config.account_rec_type
                try:
                    account_record = salesforce_client.create_account(account_name, **a_details)
                except Exception as e:
                    message = f"Error creating Salesforce Account for SEED property {property_view.id}: {_salesforce_error_text(e)}"
                    return status, message

            account_id = account_record["Id"]
            # Note: Salesforce doesn't seem to allow direct access to the Contact "Name" field
            # but instead concatenates FirstName + LastName to make Name
            # push the Contact Name field into LastName only
            c_details = {"AccountId": account_id, "LastName": contact_info["contact_name"]}
            if config.contact_rec_type:
                c_details["RecordTypeId"] = config.contact_rec_type

            # Create contact: mapping name and email (PK) to Name and Email native Salesforce Contact Fields (no customization).
            try:
                contact_record = salesforce_client.create_contact(contact_info["email"], **c_details)
            except Exception as e:
                message = f"Error creating Salesforce Contact for SEED property {property_view.id}: {_salesforce_error_text(e)}"
                return status, message
        # add contact ID to benchmark contact params
        params[config.benchmark_contact_fieldname] = contact_record["Id"]

    """ DATA ADMIN CONTACT CREATION """
    if (
        config.data_admin_email_column_id
        and config.data_admin_contact_fieldname
        and (config.data_admin_account_name_column_id or config.default_data_admin_account_name)
    ):
        fields = {"email": config.data_admin_email_column_id, "contact_name": config.data_admin_name_column_id}

        # do we have an account_name column specified?
        if config.data_admin_account_name_column_id:
            fields["account_name"] = config.data_admin_account_name_column_id

        contact_info = {}
        for key, val in fields.items():
            colname = Column.objects.get(pk=val)
            contact_info[key] = ""
            if colname.display_name and colname.display_name in flat_state:
                contact_info[key] = flat_state[colname.display_name]
                if not contact_info[key] and key != "account_name":
                    # validate that field is not blank
                    message = f"SEED {colname.display_name} Column on property {property_view.id} is undefined. \
                                This information is needed for Salesforce Data Administration Contact creation. Update your property record with \
                                this information or clear out the contact creation Salesforce functionality on your \
                                organization settings page."
                    return status, message
            elif colname.column_name in flat_state:
                contact_info[key] = flat_state[colname.column_name]
                if not contact_info[key] and key != "account_name":
                    # validate that field is not blank
                    message = f"SEED {colname.column_name} Column on property {property_view.id} is undefined. \
                                This information is needed for Salesforce Data Administrator Contact creation. Update your property record with \
                                this information or clear out the contact creation Salesforce functionality on your \
                                organization settings page."
                    return status, message
        try:
            contact_record = salesforce_client.find_contact_by_email(contact_info["email"])
        except Exception as e:
            message = f"Error retrieving Salesforce Contact by email for property {property_view.id}: {_salesforce_error_text(e)}"
            return status, message

        if not contact_record:
            # Create Account first, then Contact (Salesforce Requirement)
            try:
                account_name = None
                if "account_name" in contact_info:
                    # validate account name
                    if valid_name(contact_info["account_name"]):
                        account_name = contact_info["account_name"]
                    elif config.default_data_admin_account_name:
                        # use default
                        account_name = config.default_data_admin_account_name
                elif config.default_data_admin_account_name:
                    account_name = config.default_data_admin_account_name
                if account_name is None:
                    # error, no valid account name
                    message = f"No data administrator account name specified in SEED or default data administrator account \
                            name given for SEED property {property_view.id}. This information is needed to create a \
                            Salesforce Contact. Update the property record or enter a default account name on \
                            the organization settings page."
                    return status, message

                account_record = salesforce_client.find_account_by_name(account_name)

            except Exception as e:
                message = f"Error retrieving Salesforce Account by name for property {property_view.id}: {_salesforce_error_text(e)}"
                return status, message

            if not account_record:
                # create account
                a_details = {}
                if config.account_rec_type:
                    a_details["RecordTypeId"] = config.account_rec_type
                try:
                    account_record = salesforce_client.create_account(contact_info["account_name"], **a_details)
                except Exception as e:
                    message = f"Error creating Salesforce Account for property {property_view.id}: {_salesforce_error_text(e)}"
                    return status, message

            account_id = account_record["Id"]
            # Note: Salesforce doesn't seem to allow direct access to the Contact "Name" field
            # but instead concatenates FirstName + LastName to make Name
            # push the Contact Name field into LastName only
            c_details = {"AccountId": account_id, "LastName": contact_info["contact_name"]}
            if config.contact_rec_type:
                c_details["RecordTypeId"] = config.contact_rec_type

            # Create contact: mapping name and email (PK) to Name and Email native Salesforce Contact Fields (no customization).
            try:
                contact_record = salesforce_client.create_contact(contact_info["email"], **c_details)
            except Exception as e:
                message = f"Error creating Salesforce Contact for property {property_view.id}: {_salesforce_error_text(e)}"
                return status, message
        # add contact ID to data admin param
        params[config.data_admin_contact_fieldname] = contact_record["Id"]

    """ SPECIAL FIELD MAPPINGS FOR LABELS AND CYCLE NAME """
    # create benchmark params
    if config.status_fieldname:
        # check if violation or compliant label is applied
        params[config.status_fieldname] = ""
        if config.compliance_label_id and config.compliance_label_id in result["labels"]:
            params[config.status_fieldname] = config.compliance_label.name
        elif config.violation_label_id and config.violation_label_id in result["labels"]:
            params[config.status_fieldname] = config.violation_label.name

    if config.labels_fieldname:
        params[config.labels_fieldname] = ";".join(result["label_names"])

    # add cycle, labels, status (if used)
    if config.cycle_fieldname:
        params[config.cycle_fieldname] = result["cycle"]["name"]

    """ CUSTOM SALESFORCE MAPPINGS FROM PROPERTY """
    # if compliance label is applied, also generate the other field mappings
    # violation label applied means we do not transfer these data fields over
    if config.compliance_label_id and config.compliance_label_id in result["labels"]:
        if config.violation_label_id and config.violation_label_id in result["labels"]:
            # if both labels are applied, error out
            template = "Property View {0} / Benchmark ID {1} : both compliant and violation labels applied. Benchmark not updated."
            message = template.format(property_id, benchmark_id)
            return status, message

        for mapping in mappings:
            params[mapping.salesforce_fieldname] = None
            colname = Column.objects.get(pk=mapping.column_id)
            field_val = None
            if colname.display_name and colname.display_name in flat_state:
                field_val = flat_state[colname.display_name]
            elif colname.column_name in flat_state:
                field_val = flat_state[colname.column_name]
            params[mapping.salesforce_fieldname] = field_val

    elif config.violation_label_id and config.violation_label_id not in result["labels"]:
        template = "Property View {0} / Benchmark ID {1} : no compliant or violation labels applied. Benchmark not updated."
        message = template.format(str(property_id), benchmark_id)
        return status, message

    """ PERFORM UPDATE """
    try:
        # determine the correct Salesforce benchmark record ID to update
        sf_benchmark_id = None
        if getattr(config, "unique_benchmark_id_fieldname", None):
            # first retrieve the correct benchmark record using the custom ID name/value:
            benchmark = salesforce_client.get_benchmark_by_custom_id(config.unique_benchmark_id_fieldname, benchmark_id)
            if not isinstance(benchmark, dict) or "Id" not in benchmark:
                # Explicit message when benchmark cannot be found/used
                message = (
                    f"Property View {property_id} / Benchmark ID {benchmark_id} : "
                    f"benchmark not found in Salesforce using "
                    f"{config.unique_benchmark_id_fieldname}={benchmark_id}. Benchmark not updated."
                )
                return status, message
            sf_benchmark_id = benchmark["Id"]
        else:
            # fallback: assume benchmark_id is already the Salesforce benchmark ID. It comes from the property's data,
            # which members can edit, and it's put into the API path
            if not is_salesforce_id(benchmark_id):
                message = f"Property View {property_id} / Benchmark ID {benchmark_id} : not a Salesforce record ID. Benchmark not updated."
                return status, message
            sf_benchmark_id = benchmark_id
            # print(f" no unique benchmark id fieldname configured; using provided benchmark ID directly: {sf_benchmark_id}")
        salesforce_client.update_benchmark(sf_benchmark_id, **params)

        status = True

        # check whether label should be removed flag
        if config.delete_label_after_sync:
            remove_indication_label(property_id, config.indication_label_id)

    except Exception as e:
        salesforce_status = getattr(e, "status", None)
        error_text = _salesforce_error_text(e)
        # The error (e.g., the request URL and Salesforce's response) is logged without its traceback: the frames of the
        # Salesforce client, which error reporting (e.g., Sentry) captures, hold the access token in their request
        # headers, and the consumer secret when the client authenticated again because the token expired
        logger.error(
            "Salesforce building sync failed (organization_id=%s, property_view_id=%s, benchmark_id=%s, status=%s): %s: %s",
            org_id,
            property_id,
            benchmark_id,
            salesforce_status,
            type(e).__name__,
            error_text,
        )
        message = (
            f"Property View {property_id} / Benchmark ID {benchmark_id} : An exception of type {type(e).__name__} occurred: {error_text}"
        )

    return status, message


def remove_indication_label(property_id, label_id):
    """Remove the Indication Label (i.e. "Add to Salesforce") from SEED property
    when the config delete_label_after_sync is checked
    """
    try:
        pv = PropertyView.objects.get(pk=property_id)
        pv.labels.remove(label_id)
        pv.save()
    except Exception as e:
        # could not remove label
        # TODO: We need to save this to the logger too, not just print it.
        print(f"Error removing label: {e!s}")


def update_salesforce_properties(org_id, property_ids):
    """Update a selection of salesforce properties (not scheduled)"""

    status = False
    messages = []

    # connect
    connection_status, message, salesforce_client = check_salesforce_connection(retrieve_connection_params(org_id))
    if not connection_status:
        # connection failed
        return connection_status, [message]

    # get configs
    try:
        config = SalesforceConfig.objects.get(organization_id=org_id)
    except Exception:
        messages.append("No Salesforce configs found. Configure Salesforce on the organization settings page")
        return status, messages

    mappings = SalesforceMapping.objects.filter(organization_id=org_id)

    # update each property
    for p in property_ids:
        st, msg = update_salesforce_property(org_id, p, salesforce_client, config, mappings)

        if not st:
            # catch this failure but keep going
            messages.append(msg)

    if len(messages) == 0:
        # success across all properties
        status = True

    return status, messages


def auto_sync_salesforce_properties(org_id):
    """scheduled Salesforce properties updates"""

    status = False
    messages = []

    if not check_salesforce_enabled(org_id):
        messages.append("Salesforce Workflow is not enabled. Enable Salesforce on the organization settings page")
        return status, messages

    # get salesforce config object
    try:
        config = SalesforceConfig.objects.get(organization_id=org_id)
    except Exception:
        messages.append("No Salesforce configs found. Configure Salesforce on the organization settings page")
        return status, messages

    # don't attempt to authenticate until the organization enters its credentials (e.g., after the upgrade to OAuth)
    if not credentials_configured(retrieve_connection_params(org_id)):
        messages.append(CREDENTIALS_NOT_CONFIGURED_MESSAGE)
        return status, messages

    # get properties list that have the 'Indication Label' label applied (for adding to Salesforce)
    ind_label_id = config.indication_label_id

    # set date
    compare_date = config.last_update_date if config.last_update_date else dt.datetime(1970, 1, 1, tzinfo=get_current_timezone())

    # get IDs by label and date
    property_matches = (
        PropertyView.objects.filter(property__organization_id=org_id)
        .filter(property__updated__gt=compare_date)
        .filter(labels__in=[ind_label_id])
        .values_list("id", flat=True)
    )

    status, messages = update_salesforce_properties(org_id, list(property_matches))
    # can't email from here due to circular imports...emailing is done in tasks.py

    if len(messages) == 0:
        status = True
        # save new date only if ALL succeeded
        config.last_update_date = timezone.now()
        config.save(update_fields=["last_update_date"])

    return status, messages


def valid_name(name):
    if name is None:
        return False

    invalid_names = ["none", "n/a", "not available", ""]
    try:
        return name.lower() not in invalid_names
    except Exception:
        return False
