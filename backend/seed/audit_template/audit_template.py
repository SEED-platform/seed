"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import logging
import re
import secrets
from functools import wraps

import requests
from celery import shared_task
from dateutil import parser
from django.conf import settings
from django.utils.timezone import get_current_timezone
from django_celery_beat.models import CrontabSchedule, PeriodicTask
from lxml import etree
from lxml.builder import ElementMaker
from quantityfield.units import ureg
from tkbl import bsync_by_uniformat_code

from seed.analysis_pipelines.better.buildingsync import SEED_TO_BSYNC_RESOURCE_TYPE
from seed.building_sync.mappings import BUILDINGSYNC_URI, NAMESPACES, to_bsync_state
from seed.data_importer.utils import kbtu_thermal_conversion_factors
from seed.lib.progress_data.progress_data import ProgressData
from seed.lib.superperms.orgs.models import AccessLevelInstance, Organization
from seed.lib.tkbl.tkbl import EISA432_CODES
from seed.models import Element, Measure, Meter, MeterReading, PropertyView
from seed.utils.encrypt import decrypt_secret

_log = logging.getLogger(__name__)

AUTO_SYNC_NAME = "audit_template_sync_org-"

# Canonical list of Audit Template report types. This is the single source of truth: both the
# legacy AngularJS app and the new Angular app fetch this list from the `report_types` endpoint
# (seed.views.v3.audit_template.AuditTemplateViewSet.report_types) rather than hardcoding it.
AUDIT_TEMPLATE_REPORT_TYPES = [
    "ASHRAE Level 2 Report",
    "Atlanta Report",
    "Baltimore Energy Audit Report",
    "Berkeley Report",
    "BRICR Phase 0/1",
    "Brisbane Energy Audit Report",
    "DC BEPS Energy Audit Report",
    "DC BEPS RCx Report",
    "Demo City Report",
    "Denver Energy Audit Report",
    "EE-RLF Template",
    "Energy Trust of Oregon Report",
    "Federal Energy and Water Audit Report",
    "Los Angeles Report",
    "Minneapolis Energy Evaluation Report",
    "New York City Energy Efficiency Report",
    "Office of Recapitalization Energy Audit Report",
    "Open Efficiency Report",
    "San Francisco Report",
    "St. Louis RCx Report",
    "St. Louis Report",
    "WA Commerce Clean Buildings - Form D Report",
    "WA Commerce Grants Report",
]

# Currently default version is the latest version.
# Need to keep this version in sync with Audit Template
AT_BUILDINGSYNC_VERSION = settings.BUILDINGSYNC_VERSION


def require_token(fn):
    """Decorator to get an AT api token"""

    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        if not self.token:
            token, message = self.get_api_token()
            if not token:
                return None, message
        return fn(self, *args, **kwargs)

    return wrapper


def schedule_sync(data, org_id):
    timezone = data.get("timezone", get_current_timezone())

    # a schedule needs a day, hour, and minute
    if all(data.get(field) is not None for field in ("update_at_day", "update_at_hour", "update_at_minute")):
        # create crontab schedule
        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=data["update_at_minute"],
            hour=data["update_at_hour"],
            day_of_week=data["update_at_day"],
            day_of_month="*",
            month_of_year="*",
            timezone=timezone,
        )

        # then schedule task (create/update with new crontab)
        tasks = PeriodicTask.objects.filter(name=AUTO_SYNC_NAME + str(org_id))
        if not tasks:
            PeriodicTask.objects.create(
                crontab=schedule, name=AUTO_SYNC_NAME + str(org_id), task="seed.tasks.sync_audit_template", args=json.dumps([org_id])
            )
        else:
            task = tasks.first()
            # update crontab (if changed)
            task.crontab = schedule
            task.save()

            # Cleanup orphaned/unused crontab schedules
            CrontabSchedule.objects.exclude(id__in=PeriodicTask.objects.values_list("crontab_id", flat=True)).delete()


def _request_error_message(request_name, error):
    """
    Log a failed Audit Template request and return a message for users (and progress data) with only the response's
    status. The text of request exceptions (e.g., `HTTPError` and `ConnectionError`) includes the URL, whose query has
    the organization's token, so neither the message nor the log includes it.
    """
    response = getattr(error, "response", None)
    if response is None:
        message = "Unexpected error from Audit Template"
        _log.warning(f"{message} {request_name}: {type(error).__name__}")
        return message
    return _unexpected_status_message(request_name, response)


def _unexpected_status_message(request_name, response):
    """
    Log an unexpected Audit Template response and return a message for users (and progress data) with only its status,
    since its body may describe the request, which has the organization's token
    """
    message = f"Expected 200 response from Audit Template {request_name} but got {response.status_code} {response.reason}"
    _log.warning(message)
    return message


def toggle_audit_template_sync(audit_template_sync_enabled, org_id):
    """when audit_template_sync_enabled value is toggled, also toggle the auto sync
    task status if it exists
    """
    tasks = PeriodicTask.objects.filter(name=AUTO_SYNC_NAME + str(org_id))
    if tasks:
        task = tasks.first()
        task.enabled = bool(audit_template_sync_enabled)
        task.save()


class AuditTemplate:
    HOST = settings.AUDIT_TEMPLATE_HOST
    API_URL = f"{HOST}/api/v2"
    token = None

    def __init__(self, org_id):
        self.org_id = org_id
        self.org = Organization.objects.get(id=self.org_id)

    def _new_progress_data(self, func_name, access_level_instance_id=None):
        """
        Create progress data for a run of a task, which only users of the access level instance whose properties it
        handles (the organization's root if it handles all of them, e.g., for the scheduled sync) or its ancestors can
        read.
        """
        return ProgressData(
            func_name=func_name,
            unique_id=secrets.token_hex(16),
            organization_id=self.org.id,
            access_level_instance_id=access_level_instance_id if access_level_instance_id is not None else self.org.root.id,
        )

    def batch_get_city_submission_xml(self, view_ids, default_cycle=None, access_level_instance_id=None):
        """
        1. get city_cubmissions
        2. find views using xml fields custom_id_1 and updated for cycle start/end bounds
        3. get xmls corresponding to submissions matching a view
        4. group data by cycles
        5. update cycle grouped views in cycle batches

        if param view_ids is empty [], all SEED properties will be used to determine the correct PropertyView
        if param access_level_instance_id is given, only properties within that access level instance subtree are updated
        """
        progress_data = self._new_progress_data("batch_get_city_submission_xml", access_level_instance_id)

        _batch_get_city_submission_xml.delay(
            self.org_id, self.org.audit_template_city_id, view_ids, default_cycle, progress_data.key, access_level_instance_id
        )

        return progress_data.result(), ""

    def get_city_submission_xml(self, custom_id_1, access_level_instance_id=None):
        progress_data = self._new_progress_data("get_city_submission_xml", access_level_instance_id)

        _get_city_submission_xml.delay(
            self.org_id, self.org.audit_template_city_id, custom_id_1, progress_data.key, access_level_instance_id
        )

        return progress_data.result(), ""

    @require_token
    def get_submission(self, audit_template_submission_id: int, report_format: str = "pdf"):
        """Download an Audit Template submission report.

        Args:
            audit_template_submission_id (int): value of the "Submission ID" as seen on Audit Template
            report_format (str, optional): Report format, either `json`, `xml`, or `pdf`. Defaults to 'pdf'.

        Returns:
            requests.response: Result from Audit Template website
        """
        # supporting 'JSON', PDF', and 'XML' formats only for now
        # validate format
        if report_format.lower() not in {"json", "xml", "pdf"}:
            report_format = "pdf"

        # set headers
        accept_type = "application/" + report_format.lower()
        headers = {"accept": accept_type}

        url = f"{self.API_URL}/rp/submissions/{audit_template_submission_id}.{report_format}"
        try:
            response = requests.request("GET", url, headers=headers, params={"token": self.token}, timeout=60)

            if response.status_code != 200:
                return None, _unexpected_status_message("get_submission", response)
        except Exception as e:
            return None, _request_error_message("get_submission", e)

        return response, ""

    @require_token
    def get_city_submissions(self, city_id, status_types):
        """Return all submissions for a city"""

        headers = {"accept": "application/xml"}
        url = f"{self.API_URL}/rp/cities/{city_id}"
        per_page = 100
        idx = 1
        submissions = []
        params = {"token": self.token, "per_page": per_page}
        valid_statuses = ["Complies", "Pending", "Received", "Rejected"]
        # return all submissions for all selected status types
        for status_type in status_types.split(","):
            if status_type not in valid_statuses:
                continue

            params["status"] = status_type
            try:
                # AT submissions are paginated (max per_page = 100). Loop through all pages to return all submissions
                while True:
                    params["page"] = idx
                    response = requests.request("GET", url, headers=headers, params=params, timeout=60)
                    # Raise an exception for non 2XX responses
                    response.raise_for_status()

                    data = response.json()
                    submissions.extend(data)
                    if len(data) < per_page:
                        break
                    idx += 1

            except Exception as e:
                return None, _request_error_message("get_city_submissions", e)

        return submissions, ""

    def get_api_token(self):
        if not self.org.at_organization_token or not self.org.audit_template_user or not self.org.audit_template_password:
            return None, "An Audit Template organization token, user email and password are required!"
        token = decrypt_secret(self.org.at_organization_token, context=f"organization {self.org.id} at_organization_token")
        password = decrypt_secret(self.org.audit_template_password, context=f"organization {self.org.id} audit_template_password")
        if not token or not password:
            return None, "The Audit Template credentials can't be decrypted. Please re-enter them in the organization settings."

        url = f"{self.API_URL}/users/authenticate"
        # Send data as form-data to handle special characters like '%'
        form_data = {
            "organization_token": (None, token),
            "email": (None, self.org.audit_template_user),
            "password": (None, password),
        }
        headers = {"Accept": "application/xml"}

        try:
            response = requests.request("POST", url, headers=headers, files=form_data, timeout=60)
            if response.status_code != 200:
                return None, _unexpected_status_message("get_api_token", response)
        except Exception as e:
            return None, _request_error_message("get_api_token", e)

        # Return failures like the others, rather than raising, so that callers report them (e.g., a background task
        # finishes its progress with the error, instead of leaving clients polling it forever). The messages don't include
        # the response body, which can describe the request (e.g., the organization token and password).
        try:
            response_body = response.json()
        except ValueError:
            message = "Expected a JSON response from Audit Template get_api_token"
            _log.warning(message)
            return None, message

        # instead of pinging AT for tokens every time, use existing token.
        self.token = response_body.get("token") if isinstance(response_body, dict) else None
        if not self.token:
            message = "Expected a token from Audit Template get_api_token"
            _log.warning(message)
            return None, message
        return self.token, ""

    @require_token
    def batch_export_to_audit_template(self, view_ids, access_level_instance_id=None):
        """
        :param access_level_instance_id: int, ID of the access level instance that the views were limited to (see
            `_new_progress_data`)
        """
        progress_data = self._new_progress_data("batch_export_to_audit_template", access_level_instance_id)
        progress_data.total = len(view_ids)
        progress_data.save()

        # the task gets its own token, since task arguments are stored by the broker and included in error reports
        _batch_export_to_audit_template.delay(self.org_id, view_ids, progress_data.key)

        return progress_data.result(), []

    def display_name(self, state):
        """
        The property's name as the app shows it: its display field, a column or an extra data field, or else
        "Property <id>"
        """
        field = self.org.property_display_field
        name = getattr(state, field, None) or (state.extra_data or {}).get(field)
        if name:
            return name
        view = state.propertyview_set.first()
        return f"Property {view.property_id}" if view else "Property"

    def export_to_audit_template(self, state, token, file_only=False):
        url = f"{self.API_URL}/building_sync/upload"
        display_field = self.display_name(state)

        if state.audit_template_building_id and not file_only:
            return None, ["info", f"{display_field}: Existing Audit Template Property"]

        try:
            xml_string, messages = self.build_xml(state, self.org.audit_template_report_type, display_field)

            if not xml_string:
                return None, messages
            if file_only:
                return xml_string, messages
        except Exception as e:
            return None, ["error", f"{display_field}: Unexpected error creating building xml {e}"]

        try:
            files = {"audit_file": ("at_export.xml", xml_string)}
            body = {"token": token}
            response = requests.request("POST", url, data=body, files=files, timeout=60)
            if response.status_code != 200:
                return None, ["error", f"{display_field}: {_unexpected_status_message('upload', response)}"]
        except Exception as e:
            return None, ["error", f"{display_field}: {_request_error_message('upload', e)}"]

        return response, []

    def validate_state_for_xml(self, state, display_field):
        missing_fields = []
        expected_fields = ["gross_floor_area", "postal_code", "property_name", "year_built"]
        for field in expected_fields:
            if getattr(state, field) is None:
                missing_fields.append(field)

        if missing_fields:
            missing_fields = ", ".join(missing_fields)
            messages = ["error", f"Validation Error. {display_field} must have {missing_fields}"]
            return False, messages

        return True, []

    def build_xml(self, state, report_type, display_field):
        valid, messages = self.validate_state_for_xml(state, display_field)
        if not valid:
            return None, messages

        view = state.propertyview_set.first()
        org = view.property.organization

        # Retrieve unique tax Identifier to use. Default is custom_ID_1.
        tracking_id = state.custom_id_1
        if org.audit_template_tracking_id_field:
            if org.audit_template_tracking_id_field in state._meta.fields:
                tracking_id = getattr(state, org.audit_template_tracking_id_field)
            elif org.audit_template_tracking_id_field in state.extra_data:
                tracking_id = state.extra_data[org.audit_template_tracking_id_field]

        gfa = state.gross_floor_area
        if isinstance(gfa, int):
            gross_floor_area = str(gfa)
        elif gfa.units != ureg.feet**2:
            gross_floor_area = str(gfa.to(ureg.feet**2).magnitude)
        else:
            gross_floor_area = str(gfa.magnitude)

        # set up some IDs for XML
        facility_id = "Facility-1"
        site_id = "Site-1"
        building_id = "Building-1"
        report_id = "Report-1"

        # TODO: BuildingSync version is very hardcoded here...use env var

        XSI_URI = "http://www.w3.org/2001/XMLSchema-instance"
        nsmap = {
            "xsi": XSI_URI,
        }
        nsmap.update(NAMESPACES)
        em = ElementMaker(namespace=BUILDINGSYNC_URI, nsmap=nsmap)
        metering_scenarios = _build_metering_scenarios(em, view.property.id, building_id) if org.audit_template_export_meters else []

        doc = em.BuildingSync(
            {
                etree.QName(
                    XSI_URI, "schemaLocation"
                ): f"http://buildingsync.net/schemas/bedes-auc/2019 https://raw.github.com/BuildingSync/schema/v{AT_BUILDINGSYNC_VERSION}/BuildingSync.xsd",
                "version": AT_BUILDINGSYNC_VERSION,
            },
            em.Facilities(
                em.Facility(
                    {"ID": facility_id},
                    em.Sites(
                        em.Site(
                            {"ID": site_id},
                            em.Buildings(
                                em.Building(
                                    {"ID": building_id},
                                    em.PremisesName(state.property_name),
                                    em.PremisesIdentifiers(
                                        em.PremisesIdentifier(
                                            em.IdentifierLabel("Custom"),
                                            em.IdentifierCustomName(org.audit_template_tracking_id_name),
                                            em.IdentifierValue(str(tracking_id)),
                                        )
                                    ),
                                    _build_address(em, state),
                                    # Conditionally include FederalBuilding element
                                    *(_build_federal_element(em, state, org) if org.audit_template_export_federal else []),
                                    em.FloorAreas(
                                        em.FloorArea(
                                            em.FloorAreaType("Gross"),
                                            em.FloorAreaValue(gross_floor_area),
                                        ),
                                    ),
                                    em.YearOfConstruction(str(state.year_built)),
                                )
                            ),
                        )
                    ),
                    *([] if not org.audit_template_export_measures else _build_measures_element(em, view.property.id, building_id)),
                    em.Reports(
                        em.Report(
                            {"ID": report_id},
                            *([em.Scenarios(*metering_scenarios)] if len(metering_scenarios) > 0 else []),
                            em.LinkedPremisesOrSystem(
                                em.Building(em.LinkedBuildingID({"IDref": building_id})),
                            ),
                            em.UserDefinedFields(
                                em.UserDefinedField(
                                    em.FieldName("Audit Template Report Type"),
                                    em.FieldValue(str(report_type).strip()),
                                ),
                            ),
                        )
                    ),
                )
            ),
        )

        return etree.tostring(doc, pretty_print=True).decode("utf-8"), []

    def update_export_results(self, view_id, results, status, **extra_fields):
        results.setdefault(status, {"count": 0, "details": []})
        results[status]["count"] += 1
        results[status]["details"].append({"view_id": view_id, **extra_fields})


def _build_address(em, state):
    address_elements = []
    if state.address_line_1:
        address_elements.append(
            em.StreetAddressDetail(
                em.Simplified(em.StreetAddress(state.address_line_1)),
            )
        )
    if state.city:
        address_elements.append(em.City(state.city))

    if state.state:
        address_elements.append(em.State(to_bsync_state(state.state)))

    if state.postal_code:
        # add postal code truncated to 5 first digits
        address_elements.append(em.PostalCode(str(state.postal_code[:5])))

    return em.Address(*address_elements)


def _build_metering_scenarios(em, property_id, building_id):
    scenario_base = "Scenario-"
    scenario_counter = 0

    # grab Electricity_GRID meter. if it doesn't exist, then ELECTRICITY meter (AT wants this in kWh)
    meters_elec = Meter.objects.filter(property_id=property_id, type__in=[Meter.ELECTRICITY_GRID, Meter.ELECTRICITY])
    if len(meters_elec) > 1:
        # get ELECTRICITY_GRID
        meters_elec = Meter.objects.filter(property_id=property_id, type=Meter.ELECTRICITY_GRID)

    # make sure there are meterreadings. Right now we are retrieving all readings for this meter
    # TODO: should we be looking at dates here? (get meter data that matches the current cycle?)
    if len(meters_elec) == 0 or meters_elec.first().meter_readings.count() == 0:
        meters_elec = []

    # then grab NATURAL_GAS (AT wants this in therms)
    meters_ng = Meter.objects.filter(property_id=property_id, type__in=[Meter.NATURAL_GAS])
    if len(meters_ng) == 0 or meters_ng.first().meter_readings.count() == 0:
        meters_ng = []

    # concatenate the meters_elec and meters results
    meters = list(meters_elec) + list(meters_ng)

    # make sure there's at least 1 meter, if not return empty list
    if len(meters) == 0:
        return []

    # create root element
    root = em.RootElement()

    # now make the available energy meter
    scenario_counter += 1
    scenario = em.Scenario(
        {"ID": f"{scenario_base}{scenario_counter}"},
        em.ScenarioName("Audit Template Available Energy"),
        em.TemporalStatus("Current"),
        em.ScenarioType(em.Other()),
        _build_resource_uses(em, property_id, meters, "available", use_meter_ids=False),
        em.LinkedPremises(
            em.Building(em.LinkedBuildingID({"IDref": building_id})),
        ),
        em.UserDefinedFields(
            em.UserDefinedField(
                em.FieldName("Other Scenario Type"),
                em.FieldValue("Audit Template Available Energy"),
            ),
        ),
    )
    root.append(scenario)

    # now make the scenarios with meter data in them (1 per meter)
    for meter in meters:
        scenario_counter += 1
        scenario = em.Scenario(
            {"ID": scenario_base + str(scenario_counter)},
            em.ScenarioName(f"Audit Template Energy Meter Readings - {SEED_TO_BSYNC_RESOURCE_TYPE.get(meter.type, 'Other')}"),
            em.TemporalStatus("Current"),
            em.ScenarioType(em.Other()),
            _build_resource_uses(em, property_id, [meter], "meters", True),
            _build_time_series_data(em, property_id, meter),
            _build_all_resource_totals(em, meter),
            em.LinkedPremises(
                em.Building(em.LinkedBuildingID({"IDref": building_id})),
            ),
            em.UserDefinedFields(
                em.UserDefinedField(
                    em.FieldName("Other Scenario Type"),
                    em.FieldValue("Audit Template Energy Meter Readings"),
                ),
            ),
        )
        root.append(scenario)
    return root


def _build_all_resource_totals(em, meter):
    resource_total_base = "AllResourceTotal-"
    timeseries_id_base = "TimeSeries-"

    # all meter readings are stored in kBtu. Need to be converted to send over to AT
    factors = kbtu_thermal_conversion_factors("US")
    kBtu_to_kWh = factors["Electric"]["kWh (thousand Watt-hours)"]
    kBtu_to_therms = factors["Natural Gas"]["therms"]

    meter_readings = MeterReading.objects.filter(meter_id=meter.id)
    if len(meter_readings) == 0:
        return []

    return em.AllResourceTotals(
        {},
        *[
            em.AllResourceTotal(
                {"ID": f"{resource_total_base}{meter.id}-{i + 1}"},
                em.EndUse("All end uses"),
                em.ResourceBoundary("Site"),
                em.SiteEnergyUse(
                    str(meter_reading.reading / kBtu_to_kWh)
                    if SEED_TO_BSYNC_RESOURCE_TYPE.get(meter.type, "Other")
                    else str(meter_reading.reading / kBtu_to_therms)
                ),
                em.UserDefinedFields(
                    em.UserDefinedField(em.FieldName("Linked Time Series ID"), em.FieldValue(f"{timeseries_id_base}{meter.id}-{i + 1}"))
                ),
            )
            for i, meter_reading in enumerate(meter_readings)
        ],
    )


def _build_time_series_data(em, property_id, meter):
    timeseries_id_base = "TimeSeries-"
    resource_use_base = "ResourceUse-"
    meter_readings = MeterReading.objects.filter(meter_id=meter.id)

    if len(meter_readings) == 0:
        return []

    return em.TimeSeriesData(
        {},
        *[
            em.TimeSeries(
                {"ID": f"{timeseries_id_base}{meter.id}-{i + 1}"},
                em.ReadingType("Peak"),
                em.TimeSeriesReadingQuantity("Voltage"),
                em.StartTimestamp(meter_reading.start_time.isoformat()),
                em.EndTimestamp(meter_reading.end_time.isoformat()),
                # em.IntervalReading(str(meter_reading.reading)),
                em.IntervalFrequency("Other"),
                em.ResourceUseID(
                    {"IDref": f"{resource_use_base}{meter.id}"},
                ),
            )
            for i, meter_reading in enumerate(meter_readings)
        ],
    )


def _build_resource_uses(em, property_id, meters, scenario_type, use_meter_ids=True):
    resource_use_base = "ResourceUse-"
    # for now just pass in electricity and natural gas meters
    # the ResourceUse element in the "Audit Template Available Energy" scenario is slightly
    # different than the one in the "Audit Template Energy Meter Readings" scenario
    # TODO: there could be additional meter types we want to send over to AT in the future
    return em.ResourceUses(
        {},
        *[
            em.ResourceUse(
                {"ID": f"{resource_use_base}{meter.id}" if use_meter_ids else f"{resource_use_base}{i + 1}"},
                em.EnergyResource(SEED_TO_BSYNC_RESOURCE_TYPE.get(meter.type, "Other")),
                em.ResourceBoundary("Site"),
                em.ResourceUnits("kWh" if SEED_TO_BSYNC_RESOURCE_TYPE.get(meter.type, "Other") == "Electricity" else "therms"),
                em.EndUse("All end uses") if scenario_type == "available" else em.SharedResourceSystem("Not shared"),
            )
            for i, meter in enumerate(meters)
        ],
    )


def _build_measures_element(em, property_id, building_id):
    measure_base = "Measure-"
    measure_tuples = _get_measures(property_id)
    if len(measure_tuples) == 0:
        return []

    return [
        em.Measures(
            {},
            *[
                em.Measure(
                    {"ID": f"{measure_base}{i}"},
                    em.LinkedPremises(
                        em.Building(em.LinkedBuildingID({"IDref": building_id})),
                    ),
                    em.TechnologyCategories(
                        {},
                        em.TechnologyCategory(
                            getattr(em, tc)(
                                {},
                                em.MeasureName(mn),
                            )
                        ),
                    ),
                    em.CustomMeasureName(mn),
                    em.LongDescription(mn),
                )
                for i, (tc, mn) in enumerate(_get_measures(property_id))
            ],
        )
    ]


def _build_federal_element(em, state, org):
    """example:
    <auc:FederalBuilding>
        <auc:Agency>DOD</auc:Agency>
        <auc:SubAgency>Army</auc:SubAgency>
        <auc:SubAgencySubLevel1>Accountable Organization</auc:SubAgencySubLevel1>
        <auc:SubAgencySubLevel2>Accountable Sub Org</auc:SubAgencySubLevel2>
        <auc:FederalFacility>Installation</auc:FederalFacility>
        <auc:FacilitySubLevel1>Site</auc:FacilitySubLevel1>
        <auc:FacilitySubLevel2>Site</auc:FacilitySubLevel2>
        <auc:FacilityNumber>123456</auc:FacilityNumber>
        <auc:PrimaryCategoryCode>123456</auc:PrimaryCategoryCode>
    </auc:FederalBuilding>
    """

    # Get the full path as names
    ali = state.propertyview_set.first().property.access_level_instance
    ali_names = ali.get_path()  # This should return a list of names

    # get agency
    agency = None
    if org.audit_template_federal_agency:
        agency = org.audit_template_federal_agency

    # Start with agency as the base value for fallback
    previous_value = agency

    # TODO: return nothing if not top-level agency is listed?

    # SubAgency - look for access_level_names[0] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 0:
        subagency = ali_names.get(org.access_level_names[0], previous_value)
        previous_value = subagency
    else:
        subagency = previous_value

    # SubAgencySubLevel1 - look for access_level_names[1] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 1:
        subagency_level_1 = ali_names.get(org.access_level_names[1], previous_value)
        previous_value = subagency_level_1
    else:
        subagency_level_1 = previous_value

    # SubAgencySubLevel2 - look for access_level_names[2] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 2:
        subagency_level_2 = ali_names.get(org.access_level_names[2], previous_value)
        previous_value = subagency_level_2
    else:
        subagency_level_2 = previous_value

    # FederalFacility - look for access_level_names[3] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 3:
        facility = ali_names.get(org.access_level_names[3], previous_value)
        previous_value = facility
    else:
        facility = previous_value

    # FacilitySubLevel1 - look for access_level_names[4] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 4:
        facility_level_1 = ali_names.get(org.access_level_names[4], previous_value)
        previous_value = facility_level_1
    else:
        facility_level_1 = previous_value

    # FacilitySubLevel2 - look for access_level_names[5] in ali_names, fallback to previous_value
    if len(org.access_level_names) > 5:
        facility_level_2 = ali_names.get(org.access_level_names[5], previous_value)
    else:
        facility_level_2 = previous_value

    # assume facility number is in a extra data field named "Facility Number" and Category code is in "Category Code"
    facility_number = None
    primary_category_code = None

    # facility number and category code are not canonical fields
    if state.extra_data:
        # Look for facility number with different casing/formatting
        for field_name in ["Facility Number", "facility number", "facility_number"]:
            facility_number = state.extra_data.get(field_name)
            if facility_number:
                break

        # Look for category code with different variations
        for field_name in ["Category Code", "category code", "category_code"]:
            primary_category_code = state.extra_data.get(field_name)
            if primary_category_code:
                break

    # Build federal sub-elements only for fields that have values
    federal_elements = []

    if agency:
        federal_elements.append(em.Agency(agency))
    if subagency:
        federal_elements.append(em.SubAgency(subagency))
    if subagency_level_1:
        federal_elements.append(em.SubAgencySubLevel1(subagency_level_1))
    if subagency_level_2:
        federal_elements.append(em.SubAgencySubLevel2(subagency_level_2))
    if facility:
        federal_elements.append(em.FederalFacility(facility))
    if facility_level_1:
        federal_elements.append(em.FacilitySubLevel1(facility_level_1))
    if facility_level_2:
        federal_elements.append(em.FacilitySubLevel2(facility_level_2))
    if facility_number:
        federal_elements.append(em.FacilityNumber(str(facility_number)))
    if primary_category_code:
        federal_elements.append(em.PrimaryCategoryCode(str(primary_category_code)))

    # Only return FederalBuilding if there are sub-elements
    if federal_elements:
        return [em.FederalBuilding(*federal_elements)]
    else:
        return []


def _get_measures(property_id):
    """Elements/TKBL implementation specific"""
    # TODO: revise this code to be able to export Recommended measures that were added to SEED via Audit Template import?
    tkbl_elements = Element.objects.filter(property_id=property_id, code__code__in=EISA432_CODES).order_by("remaining_service_life")[:3]
    bsync_measure_dicts = [x for e in tkbl_elements for x in bsync_by_uniformat_code(e.code.code)]

    bsync_measure_tuples = set()
    for bsync_measure_dict in bsync_measure_dicts:
        category = Measure.objects.filter(category_display_name=bsync_measure_dict["cat_lev1"]).order_by("-schema_version").first().category
        category = "".join(word.capitalize() for word in category.split("_"))
        # SPECIAL case: HVAC
        category = re.sub(r"Hvac", lambda x: x.group().upper(), category)

        bsync_measure_tuples.add((category, bsync_measure_dict["eem_name"]))

    return bsync_measure_tuples


def _filter_by_access_level(property_views, access_level_instance_id):
    """Limit PropertyViews to an access level instance subtree, if one is given"""
    if access_level_instance_id is None:
        return property_views
    ali = AccessLevelInstance.objects.get(pk=access_level_instance_id)
    return property_views.filter(
        property__access_level_instance__lft__gte=ali.lft,
        property__access_level_instance__rgt__lte=ali.rgt,
    )


@shared_task
def _batch_get_city_submission_xml(org_id, city_id, view_ids, default_cycle, progress_key, access_level_instance_id=None):
    """
    1. get city_cubmissions
    2. find views using xml fields custom_id_1 and updated for cycle start/end bounds
    3. if a default cycle is given, attempt to import xml in the given cycle if no matches are found by start/end bounds
    4. get xmls corresponding to submissions matching a view
    5. group data by cycles
    6. update cycle grouped views in cycle batches
    """
    org = Organization.objects.get(pk=org_id)
    status_types = org.audit_template_status_types
    audit_template = AuditTemplate(org_id)
    progress_data = ProgressData.from_key(progress_key)

    submissions, messages = audit_template.get_city_submissions(city_id, status_types)
    if not submissions:
        progress_data.finish_with_error(messages)
        return None, messages
    # Progress data is difficult to calculate as not all submissions will need an xml
    # Each xml has 2 steps (get and update)
    progress_data.total = len(submissions) * 2
    progress_data.save()

    # Need to specify Cycle. Current implementation uses xml field 'updated_at'
    # ideally use 'audit_date' but 'audit_date' is not a field in the returned AT xml.

    # filering for cycles that contain 'updated_at' makes the query more difficult
    # without placing dates it could be a simple view.filter(state__custom_id_1__in=custom_ids)
    # however that could return multiple views across many cycles
    # filtering by custom_id and 'updated_at' will require looping through results to query views

    property_views = _filter_by_access_level(PropertyView.objects.filter(state__organization_id=org_id), access_level_instance_id)
    if view_ids:
        property_views = property_views.filter(id__in=view_ids)

    xml_data_by_cycle = {}
    # TODO: fix this to programmatically determine what tax_id maps to from the audit template org settings
    # TODO: Default is custom_id_1
    for sub in submissions:
        custom_id_1 = sub["tax_id"]
        created_at = parser.parse(sub["created_at"])

        filter_criteria = {
            "property__organization": org_id,
            "state__custom_id_1": custom_id_1,
            "cycle__start__lte": created_at,
            "cycle__end__gte": created_at,
        }

        if org.audit_template_conditional_import:
            updated_at = parser.parse(sub["updated_at"])
            filter_criteria["state__updated__lte"] = updated_at

        view = property_views.filter(**filter_criteria).first()
        progress_data.step("Getting XML for submissions...")
        if view:
            # if a view is found, get the xml for the submission
            xml, _ = audit_template.get_submission(sub["id"], "xml")

            if hasattr(xml, "text"):
                if not xml_data_by_cycle.get(view.cycle.id):
                    xml_data_by_cycle[view.cycle.id] = []

                xml_data_by_cycle[view.cycle.id].append(
                    {"property_view": view.id, "matching_field": custom_id_1, "xml": xml.text, "updated_at": sub["updated_at"]}
                )
        # if no view is found, check if a default cycle is given
        elif default_cycle:
            # use the default cycle to create a view
            view = property_views.filter(state__custom_id_1=custom_id_1, cycle=default_cycle).first()
            if view:
                xml, _ = audit_template.get_submission(sub["id"], "xml")

                if hasattr(xml, "text"):
                    if not xml_data_by_cycle.get(default_cycle):
                        xml_data_by_cycle[default_cycle] = []

                    xml_data_by_cycle[default_cycle].append(
                        {"property_view": view.id, "matching_field": custom_id_1, "xml": xml.text, "updated_at": sub["updated_at"]}
                    )

    from seed.views.v3.properties import PropertyViewSet

    property_view_set = PropertyViewSet()
    # Update is cycle based, going to have update in cycle specific batches
    combined_results = {"success": 0, "failure": 0, "data": []}
    try:
        for cycle, xmls in xml_data_by_cycle.items():
            # does progress_data need to be recursively passed?
            results = property_view_set.batch_update_with_building_sync(xmls, org_id, cycle, progress_data.key, finish=False)
            combined_results["success"] += results["success"]
            combined_results["failure"] += results["failure"]
            combined_results["data"].extend(results["data"])
    except Exception:
        _log.exception("Failed to update properties from Audit Template submissions")
        return progress_data.finish_with_error("Unexpected Error")

    progress_data.finish_with_success(combined_results)


@shared_task
def _get_city_submission_xml(org_id, city_id, custom_id_1, progress_key, access_level_instance_id=None):
    """
    1. get city_cubmissions
    2. find view using xml fields custom_id_1 and updated for cycle start/end bounds
    3. get xml corresponding to submission matching a view
    4. update view
    """
    org = Organization.objects.get(pk=org_id)
    status_types = org.audit_template_status_types
    audit_template = AuditTemplate(org_id)
    progress_data = ProgressData.from_key(progress_key)

    submissions, messages = audit_template.get_city_submissions(city_id, status_types)
    if not submissions:
        progress_data.finish_with_error(messages)
        return None, messages
    # Progress data is difficult to calculate as not all submissions will need an xml
    # Each xml has 2 steps (get and update)
    progress_data.total = len(submissions) * 2
    progress_data.save()

    submissions = [sub for sub in submissions if sub["tax_id"] == custom_id_1]
    if not submissions:
        return progress_data.finish_with_error(f"No matching submissions for custom id: {custom_id_1}")
    sub = submissions[0]
    created_at = parser.parse(sub["created_at"])

    property_views = _filter_by_access_level(PropertyView.objects.filter(property__organization=org_id), access_level_instance_id)
    view = property_views.filter(
        state__custom_id_1=custom_id_1,
        cycle__start__lte=created_at,
        cycle__end__gte=created_at,
    ).first()

    if not view:
        return progress_data.finish_with_error("No such resource.")

    progress_data.step("Getting XML for submissions...")
    xml, _ = audit_template.get_submission(sub["id"], "xml")
    if not hasattr(xml, "text"):
        return progress_data.finish_with_error("Could not get the submission's XML from Audit Template")
    xmls = [{"property_view": view.id, "matching_field": custom_id_1, "xml": xml.text, "updated_at": sub["updated_at"]}]

    from seed.views.v3.properties import PropertyViewSet

    property_view_set = PropertyViewSet()
    # Update is cycle based, going to have update in cycle specific batches

    try:
        results = property_view_set.batch_update_with_building_sync(xmls, org_id, view.cycle.id, progress_data.key, finish=False)
        if results.get("success"):
            message = {"message": "Successfully updated property"}
        else:
            message = {"message": "Failed to update property"}
    except Exception:
        _log.exception("Failed to update a property from an Audit Template submission")
        return progress_data.finish_with_error("Unexpected Error")

    progress_data.finish_with_success(message)


@shared_task
def _batch_export_to_audit_template(org_id, view_ids, progress_key):
    audit_template = AuditTemplate(org_id)
    progress_data = ProgressData.from_key(progress_key)
    token, message = audit_template.get_api_token()
    if not token:
        progress_data.finish_with_error(message)
        return
    views = PropertyView.objects.filter(id__in=view_ids, state__organization_id=org_id).select_related("state").order_by("id")
    results = {}

    for view in views:
        state = view.state
        response, messages = audit_template.export_to_audit_template(state, token)

        if not response:
            audit_template.update_export_results(view.id, results, messages[0], message=messages[1])
            progress_data.step("Exporting properties to Audit Template...")

            continue

        at_building_id = None
        for k, v in response.json()["rp_buildings"].items():
            if "Building-" in k:
                at_building_id = v.split("/")[-1]
                break

        if at_building_id:
            state.audit_template_building_id = at_building_id
            state.save()
            audit_template.update_export_results(view.id, results, "success", at_building_id=at_building_id)
        else:
            audit_template.update_export_results(
                view.id, results, "error", message="Unexpected Response from Audit Template. Could not find AT Building ID in response."
            )

        progress_data.update_summary(results)
        progress_data.step("Exporting properties to Audit Template...")

    progress_data.finish_with_success(results)
