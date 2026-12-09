"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import hashlib
import json
import logging
import re
import secrets
import time
from datetime import date, datetime
from io import BytesIO

import openpyxl
import requests
import xmltodict
from django.http import HttpResponse, JsonResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.viewsets import GenericViewSet

from seed.utils.api_schema import AutoSchemaHelper

_log = logging.getLogger(__name__)

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# How many times to ask Portfolio Manager for a meter download that another request replaced
METER_DOWNLOAD_ATTEMPTS = 3


class PMError(Exception):
    pass


class _DownloadFailedError(PMError):
    """The custom download's file couldn't be fetched, e.g., while another request regenerated it"""


def _inspect_download(content, start_date, end_date):
    """returns what identifies a custom download: how many properties it has, the ids of those with meters (from its
    Meters sheet), whether all its meter readings overlap the dates, and a digest of its sheets' rows

    The count includes properties without meters, which aren't listed, but not requested ids that Portfolio Manager left
    out (e.g., ones that aren't in the account). The download doesn't say which dates it was requested for, so a reading
    outside them is the only sign of another request's dates. The digest leaves out each sheet's first rows, which say
    when the download was made. Returns None if the download isn't in that format.

    :param content: bytes, the downloaded .xlsx file
    :returns: (int, frozenset of ints, bool, str), or None
    """

    def day(value):
        return value.date() if isinstance(value, datetime) else value if isinstance(value, date) else None

    try:
        workbook = openpyxl.load_workbook(BytesIO(content), read_only=True)
    except Exception:
        return None
    try:
        total, ids, listed, in_range, digest = None, set(), False, True, hashlib.sha256()
        for sheet in workbook.worksheets:
            header = None
            for row in sheet.iter_rows(values_only=True):
                if header is not None:
                    digest.update(repr(row).encode())
                    cells = dict(zip(header, row, strict=False))
                    value = cells.get("Portfolio Manager ID")
                    if sheet.title == "Meters" and (isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit())):
                        ids.add(int(value))
                    # Portfolio Manager only includes readings within the dates, but overlapping them is enough here.
                    # Delivered meters' readings have a delivery date instead, and "Not Available" for the others
                    first, last = (day(cells.get(column)) or day(cells.get("Delivery Date")) for column in ("Start Date", "End Date"))
                    if (first and first > end_date.date()) or (last and last < start_date.date()):
                        in_range = False
                elif "Portfolio Manager ID" in row:
                    header = row
                    listed = listed or sheet.title == "Meters"
                elif sheet.title == "Meters" and (match := re.fullmatch(r"Total Properties: (\d+)", str(row[0] if row else "").strip())):
                    total = int(match[1])
        return None if total is None or not listed else (total, frozenset(ids), in_range, digest.hexdigest())
    except Exception:
        # a read-only workbook's sheets are parsed as they're read, so a malformed one fails here
        return None
    finally:
        workbook.close()


class PortfolioManagerSerializer(serializers.Serializer):
    pass


class PortfolioManagerViewSet(GenericViewSet):
    """
    This ViewSet contains four API views: /template_list/, /report/, /download/, and /custom_download/ that are used to interface SEED with ESPM
    """

    queryset = ()
    serializer_class = PortfolioManagerSerializer

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {"username": "string", "password": "string"}, description="ESPM account credentials.", required=["username", "password"]
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {"status": "string", "templates": ["object"]},
                description="ESPM report templates and their child data request rows, each with `display_name` and `z_seed_child_row` keys added",
            ),
        },
    )
    @action(detail=False, methods=["POST"])
    def template_list(self, request):
        """
        This API view makes a request to ESPM for the list of available report templates, including root templates and
        child data requests.
        ---
        This API responds with a JSON object with two keys: status, which will be a string -
        either error or success.  If successful, a second key, templates, will hold the list of templates from ESPM. If
        not successful, a second key, message, will include an error description that can be presented on the UI.
        """
        if "username" not in request.data:
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing username for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if "password" not in request.data:
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing password for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        username = request.data["username"]
        password = request.data["password"]
        pm = PortfolioManagerImport(username, password)
        try:
            possible_templates = pm.get_list_of_report_templates()
        except PMError as pme:
            return JsonResponse({"status": "error", "message": str(pme)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"status": "success", "templates": possible_templates})

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {
                "username": "string",
                "password": "string",
                "template": "object",
                "report_format": (("XML", "XML"), ("EXCEL", "EXCEL")),
            },
            description=(
                "ESPM account credentials, a template object (copied from the template_list response) and the report format "
                '(defaults to "XML"). An "EXCEL" report is returned as a file.'
            ),
            required=["username", "password", "template"],
        ),
        responses={
            (200, "application/json"): AutoSchemaHelper.schema_factory(
                {"status": "string", "properties": ["object"]}, description="Properties parsed from the generated XML report"
            ),
            (200, XLSX_CONTENT_TYPE): OpenApiTypes.BINARY,
        },
    )
    @action(detail=False, methods=["POST"])
    def report(self, request):
        """
        This API view makes a request to ESPM to generate and download a report based on a specific template.
        ---
        This API responds with a JSON object with two keys: status, which will be a string -
        either error or success.  If successful, a second key, properties, will hold the list of properties found in
        this generated report.  If not successful, a second key, message, will include an error description that can be
        presented on the UI.
        """

        if "username" not in request.data:
            _log.debug(f"Invalid call to PM worker: missing username for PM account: {request.data!s}")
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing username for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if "password" not in request.data:
            _log.debug(f"Invalid call to PM worker: missing password for PM account: {request.data!s}")
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing password for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if "template" not in request.data:
            _log.debug(f"Invalid call to PM worker: missing template for PM account: {request.data!s}")
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing template for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        username = request.data["username"]
        password = request.data["password"]
        template = request.data["template"]
        # report format defaults to XML if not provided
        report_format = request.data.get("report_format", "XML")

        pm = PortfolioManagerImport(username, password)
        try:
            try:
                if "z_seed_child_row" not in template:
                    _log.debug(f"Invalid template formulation during portfolio manager data import: {template!s}")
                    return JsonResponse(
                        {"status": "error", "message": "Invalid template formulation during portfolio manager data import"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if template["z_seed_child_row"]:
                    content = pm.generate_and_download_child_data_request_report(template, report_format)
                else:
                    content = pm.generate_and_download_template_report(template, report_format)
            except PMError as pme:
                _log.debug(f"{pme!s}: {template!s}")
                return JsonResponse({"status": "error", "message": str(pme)}, status=status.HTTP_400_BAD_REQUEST)

            if report_format == "EXCEL":
                try:
                    # return the Excel file
                    filename = "pm_report_export.xlsx"
                    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    response["Content-Disposition"] = f'attachment; filename="{filename}"'
                    response.write(content)
                    return response

                except Exception as e:
                    _log.debug(f"ERROR downloading EXCEL report: {e!s}")
                    return JsonResponse(
                        {"status": "error", "message": "Malformed XML from template download"}, status=status.HTTP_400_BAD_REQUEST
                    )

            # rest is for XML reports
            try:
                content_object = xmltodict.parse(content, dict_constructor=dict)

            except Exception:  # catch all because xmltodict doesn't specify a class of Exceptions
                _log.debug(f"Malformed XML from template download: {content!s}")
                return JsonResponse(
                    {"status": "error", "message": "Malformed XML from template download"}, status=status.HTTP_400_BAD_REQUEST
                )
            try:
                if content_object.get("report", None) is not None:
                    success, properties = pm._parse_properties_v1(content_object)
                else:
                    # assume that v2 is the correct version now
                    success, properties = pm._parse_properties_v2(content_object)
                if not success:
                    return JsonResponse({"status": "error", "message": properties}, status=status.HTTP_400_BAD_REQUEST)

            except (KeyError, TypeError):
                _log.debug(
                    f"Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?: {content_object!s}"
                )
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            return JsonResponse({"status": "success", "properties": properties})
        except Exception as e:
            _log.debug(f"{e}: {request.data!s}")
            return JsonResponse({"status": "error", "message": e}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        parameters=[AutoSchemaHelper.path_id_field("ID of the ESPM Property to download")],
        request=AutoSchemaHelper.json_body(
            {
                "username": "string",
                "password": "string",
                "filename": "string",
            },
            description="ESPM account credentials, and an optional filename for the downloaded report.",
            required=["username", "password"],
        ),
        responses={(200, XLSX_CONTENT_TYPE): OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["POST"])
    def download(self, request, pk):
        """Download a single property report from Portfolio Manager. The PK is the
        PM property ID that is on ESPM"""
        if "username" not in request.data:
            _log.debug(f"Invalid call to PM worker: missing username for PM account: {request.data!s}")
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing username for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if "password" not in request.data:
            _log.debug(f"Invalid call to PM worker: missing password for PM account: {request.data!s}")
            return JsonResponse(
                {"status": "error", "message": "Invalid call to PM worker: missing password for PM account"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        username = request.data["username"]
        password = request.data["password"]
        if "filename" not in request.data:
            filename = f"pm_{pk}_{datetime.strftime(datetime.now(), '%Y%m%d_%H%M%S')}.xlsx"
        else:
            filename = request.data["filename"]

        pm = PortfolioManagerImport(username, password)
        try:
            content = pm.return_single_property_report(pk)

            # return the excel file as the HTTP response
            response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            response.write(content)
            return response

        except PMError as pme:
            _log.debug(f"{pme!s}: PM Property ID {pk}")
            return JsonResponse({"status": "error", "message": str(pme)}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        request=AutoSchemaHelper.json_body(
            {
                "username": "string",
                "password": "string",
                "property_ids": ["string"],
                "start_date": "string",
                "end_date": "string",
            },
            description=(
                "ESPM account credentials, the ESPM Property IDs to download meter data for, and the "
                "start and end dates (MM/DD/YYYY) of the meter data."
            ),
            required=["username", "password", "property_ids", "start_date", "end_date"],
        ),
        responses={(200, XLSX_CONTENT_TYPE): OpenApiTypes.BINARY},
    )
    @action(detail=False, methods=["POST"])
    def meter_download(self, request):
        """Download the meter data of ESPM properties from Portfolio Manager as a custom download"""
        required_fields = {"username", "password", "property_ids", "start_date", "end_date"}
        missing_fields = required_fields - set(request.data.keys())
        if len(missing_fields) > 0:
            return JsonResponse(
                {"status": "error", "message": f"Invalid call to PM worker: missing fields {missing_fields}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        username = request.data["username"]
        password = request.data["password"]
        property_ids = request.data["property_ids"]
        try:
            start_date = datetime.strptime(request.data["start_date"], "%m/%d/%Y")
            end_date = datetime.strptime(request.data["end_date"], "%m/%d/%Y")
        except (TypeError, ValueError):
            return JsonResponse(
                {"status": "error", "message": "start_date and end_date must be formatted as MM/DD/YYYY"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        #  generate and download meter data
        pm = PortfolioManagerImport(username, password)
        try:
            content = pm.generate_and_download_meter_data(property_ids, start_date, end_date)
        except PMError as pme:
            _log.debug(f"{pme!s}: {property_ids!s}")
            return JsonResponse({"status": "error", "message": str(pme)}, status=status.HTTP_400_BAD_REQUEST)

        # return the Excel file
        try:
            response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            response["Content-Disposition"] = 'attachment; filename="pm_report_export.xlsx"'
            response.write(content)
        except Exception as e:
            _log.debug(f"ERROR downloading EXCEL report: {e}")
            return JsonResponse({"status": "error", "message": "Malformed XML from template download"}, status=status.HTTP_400_BAD_REQUEST)

        return response


# TODO: Move this object to /seed/utils/portfolio_manager.py
class PortfolioManagerImport:
    """This class is essentially a wrapper around the ESPM login/template/report operations"""

    def __init__(self, m_username, m_password):
        """To instantiate this class, provide ESPM username and password.  Currently, this constructor doesn't do anything
        except store the credentials.

        :param m_username: The ESPM username
        :param m_password: The ESPM password
        """

        # store the original, unmodified versions -- DO NOT ENCODE THESE
        self.username = m_username
        self.password = m_password
        self.authenticated_headers = None
        _log.debug(f"Created PortfolioManagerManager for username: {self.username}")

        # vars for the URLs if they are used in more than one place.
        self.REPORT_URL = "https://portfoliomanager.energystar.gov/pm/reports/reportData/MY_REPORTS_AND_TEMPLATES"
        # The root URL for downloading the report, code will add the template ID and the XML
        self.DOWNLOAD_REPORT_URL = "https://portfoliomanager.energystar.gov/pm/reports/download"

        self.DOWNLOAD_SINGLE_PROPERTY_REPORT_URL = "https://portfoliomanager.energystar.gov/pm/property"

    def login_and_set_cookie_header(self):
        """This method calls out to ESPM to perform a login operation and get a session authentication token.  This token
        is then stored in the proper form to allow authenticated calls into ESPM.

        :return: None
        """

        # First we need to log in to Portfolio Manager
        login_url = "https://portfoliomanager.energystar.gov/pm/j_spring_security_check"
        payload = {"j_username": self.username, "j_password": self.password}
        try:
            response = requests.post(login_url, data=payload, timeout=300)
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e

        # This returns a 200 even if the credentials are bad, so I'm having to check some text in the response
        if "The username and/or password you entered is not correct. Please try again." in response.content.decode("utf-8"):
            raise PMError("Unsuccessful response from login attempt; aborting.  Check credentials.")

        # Upon successful logging in, we should have received a cookie header that we can reuse later
        if "Cookie" not in response.request.headers:
            raise PMError("Could not find Cookie key in response headers; aborting.")
        cookie_header = response.request.headers["Cookie"]
        if "=" not in cookie_header:
            raise PMError("Malformed Cookie key in response headers; aborting.")
        cookie = cookie_header.split("=")[1]

        # Prepare the fully authenticated headers
        self.authenticated_headers = {
            "Cookie": "SESSION=" + cookie + "; org.springframework.web.servlet.i18n.CookieLocaleResolver.LOCALE=en"
        }

    def get_list_of_report_templates(self):
        """New method to support update to ESPM

        :return: Returns a list of template objects. All rows will have a z_seed_child_row key that is False for main
        rows and True for child rows
        """
        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        # get the report data
        try:
            json_authenticated_headers = self.authenticated_headers.copy()
            json_authenticated_headers["Accept"] = "application/json"
            json_authenticated_headers["Content-Type"] = "application/json"
            response = requests.get(self.REPORT_URL, headers=json_authenticated_headers, timeout=300)

        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
        if not response.status_code == status.HTTP_200_OK:
            raise PMError("Unsuccessful response from report template rows query; aborting.")

        # This endpoint now is JSON and not encoded JSON string. So just return the JSON.
        template_object = response.json()

        # We need to parse the list of report templates
        if "reportTabData" not in template_object:
            raise PMError("Could not find reportTabData key in template response; aborting.")
        templates = template_object["reportTabData"]
        template_response = []
        sorted_templates = sorted(templates, key=lambda x: x["name"])
        for t in sorted_templates:
            t["z_seed_child_row"] = False
            t["display_name"] = t["name"]
            template_response.append(t)
            if "id" not in t or "name" not in t:
                _log.debug("Template from Portfolio Manager was missing id or name field")
                continue
            _log.debug("Found template,\n id=" + str(t["id"]) + "\n name=" + str(t["name"]))
            if t.get("hasChildrenRows"):
                _log.debug("Template row has children data request rows, trying to get them now")
                children_url = f"https://portfoliomanager.energystar.gov/pm/reports/templateChildrenRows/TEMPLATE/{t['id']}"

                # SSL errors would have been caught earlier in this function and raised, so this should be ok
                children_response = requests.get(children_url, headers=self.authenticated_headers, timeout=300)
                if not children_response.status_code == status.HTTP_200_OK:
                    raise PMError("Unsuccessful response from child row template lookup; aborting.")
                try:
                    # the data are now in the string of the data key of the returned dictionary with an excessive amount of
                    # escaped double quotes.
                    # e.g., response = {"data": "{"customReportsData":"..."}"}
                    decoded = json.loads(children_response.text)  # .encode('utf-8').decode('unicode_escape')

                    # the beginning and end of the string needs to be without the doublequote. Remove the escaped double quotes
                    data_to_parse = (
                        decoded["data"]
                        .replace('"{', "{")
                        .replace('}"', "}")
                        .replace('"[{', "[{")
                        .replace('}]"', "}]")
                        .replace('\\"', '"')
                        .replace('"[]"', "[]")
                    )

                    # print(f'data to parse: {data_to_parse}')
                    child_object = json.loads(data_to_parse)["childrenRows"]
                except ValueError as e:
                    raise PMError("Malformed JSON response from report template child row query; aborting.") from e
                _log.debug("Received the following child JSON return: " + json.dumps(child_object, indent=2))
                for child_row in child_object:
                    child_row["z_seed_child_row"] = True
                    child_row["display_name"] = f"  -  {child_row['name']}"
                    template_response.append(child_row)
        return template_response

    @staticmethod
    def get_template_by_name(templates, template_name):
        """
        This method searches through a list of templates for a template that matches the specific template name

        :param templates: A list of template objects, each of which will have a name key
        :param template_name: A string name to match in the list of templates
        :return: Returns a single template object that matches the name, raises a PMExcept if no match
        """

        # Then we need to pick a single report template by name, eventually this is defined by the PM user
        matched_template = next((t for t in templates if t["name"] == template_name), None)
        if not matched_template:
            raise PMError("Could not find a matching template for this name, try a different name")
        _log.debug("Desired report name found, template info: " + json.dumps(matched_template, indent=2))
        return matched_template

    # TODO: Is there a need to call just this instead of generate_and_download...?
    def update_template_report(self, template, start_month, start_year, end_month, end_year, property_ids):
        """This method calls out to ESPM to (re)generate a specific template

        :param template: A specific template object
        :param start_month: reporting period start month
        :param start_year: reporting period start year
        :param end_month: reporting period end month
        :param end_year: reporting period end year
        :property_ids: list of property ids to include in report
        :return: TODO
        """
        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        template_report_id = template["id"]
        update_report_url = f"https://portfoliomanager.energystar.gov/pm/reports/generateData/{template_report_id}"

        new_authenticated_headers = self.authenticated_headers.copy()
        new_authenticated_headers["Content-Type"] = "application/x-www-form-urlencoded"

        try:
            response = requests.get(update_report_url, headers=self.authenticated_headers, timeout=300)
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
        if not response.status_code == status.HTTP_200_OK:
            raise PMError("Unsuccessful response from POST to update report; aborting.")
        _log.debug(f"Triggered report update,\n status code={response.status_code}\n response headers={response.headers!s}")

        return response.content

    def generate_and_download_template_report(self, matched_template, report_format="XML"):
        """
        This method calls out to ESPM to trigger generation of a report for the supplied template.  The process requires
        calling out to the generateData/ endpoint on ESPM, followed by a waiting period for the template status to be
        updated to complete.  Once complete, a download URL allows download of the report in XML or EXCEL format.

        This response content can be enormous, so ...
        TODO: Evaluate whether we should just download this XML to file here.  It would require re-reading the file
        TODO: afterwards, but it would 1) be downloaded and available for inspection/debugging, and 2) reduce the size
        TODO: of data coming through in memory during these calls, which seems to have been problematic at times

        :param matched_template: A template object down-selected from the full list found using the /template_list/ API
        :return: Full XML data report from ESPM report generation and download process
        """

        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        # We should then trigger generation of the report we selected
        template_report_id = matched_template["id"]
        generation_url = f"https://portfoliomanager.energystar.gov/pm/reports/generateData/{template_report_id}"
        try:
            response = requests.get(generation_url, headers=self.authenticated_headers, timeout=300)
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
        if not response.status_code == status.HTTP_200_OK:
            raise PMError("Unsuccessful response from POST to trigger report generation; aborting.")
        _log.debug(f"Triggered report generation,\n status code={response.status_code}\n response headers={response.headers!s}")

        # Now we need to wait while the report is being generated
        attempt_count = 0
        report_generation_complete = False
        while attempt_count < 24:
            attempt_count += 1

            # get the report data
            try:
                json_authenticated_headers = self.authenticated_headers.copy()
                json_authenticated_headers["Accept"] = "application/json"
                json_authenticated_headers["Content-Type"] = "application/json"
                response = requests.get(self.REPORT_URL, headers=json_authenticated_headers, timeout=300)
            except requests.exceptions.SSLError as e:
                raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
            if not response.status_code == status.HTTP_200_OK:
                raise PMError("Unsuccessful response from report template rows query; aborting.")

            template_objects = response.json()["reportTabData"]
            for t in template_objects:
                if "id" in t and t["id"] == template_report_id:
                    this_matched_template = t
                    break
            else:
                this_matched_template = None
            if not this_matched_template:
                raise PMError("Could not find a match for this report template id... odd at this point")
            if this_matched_template["pending"] == 1:
                time.sleep(5)
                continue
            else:
                report_generation_complete = True
                break

        if report_generation_complete:
            _log.debug(f"Report appears to have been generated successfully (attempt_count={attempt_count})")
        else:
            raise PMError("Template report not generated successfully; aborting.")

        # Finally we can download the generated report
        try:
            response = requests.get(self.download_url(template_report_id, report_format), headers=self.authenticated_headers, timeout=300)
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
        if response.status_code != status.HTTP_200_OK:
            error_message = "Unsuccessful response from GET trying to download generated report;"
            error_message += f" Generated report name: {matched_template['name']};"
            error_message += f"Tried to download report from URL: {self.download_url(template_report_id)};"
            error_message += f"Returned with a status code = {response.status_code};"
            raise PMError(error_message)
        return response.content

    def generate_and_download_child_data_request_report(self, matched_data_request, report_format="XML"):
        """
        Updated for recent update of ESPM

        This method calls out to ESPM to get the report data for a child template (a data request).  For child
        templates, the process simply requires calling out the download URL and getting the data in XML format.

        This response content can be enormous, so the same message applies here as with the main report download method
        where we should consider downloading the file itself instead of passing the XML data around in memory.

        :param matched_data_request: A child template object (template where z_seed_child_row is True)
        :param report_format
        :return: Full XML data report from ESPM report generation and download process
        """

        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        # Generate the url to download this file
        try:
            response = requests.get(
                self.download_url(matched_data_request["id"], report_format),
                headers=self.authenticated_headers,
                allow_redirects=True,
                timeout=300,
            )
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e

        if not response.status_code == status.HTTP_200_OK:
            raise PMError("Unsuccessful response from GET trying to download generated report; aborting.")

        return response.content

    def return_single_property_report(self, pm_property_id: int):
        """Return (in memory) a single property report from ESPM based on the passed
        ESPM Property ID (SEED calls this the pm_property_id). This method returns
        the XLSX file in memory with all the tabs for the single property.

        This method differs from the others in that this it does not need to know
        the template of the report, it is simply the entire ESPM record (meters and all).

        Args:
            pm_property_id (int): The ESPM Property ID to download.

        Returns:
            str: Content of an XLSX file which will need to be persisted
        """
        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        # Generate the url to download this file
        try:
            response = requests.get(
                self.download_url_single_report(pm_property_id), headers=self.authenticated_headers, allow_redirects=True, timeout=300
            )

            if response.status_code == status.HTTP_200_OK:
                return response.content
            else:
                raise PMError("Unsuccessful response from GET trying to download single report; aborting.")

        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e

    def generate_and_download_meter_data(self, pm_property_ids: list[int], start_date: datetime, end_date: datetime):
        """returns the Portfolio Manager custom download (an .xlsx file) of the properties' meters, with their readings
        between the dates

        An account has one custom download, which every request regenerates. So a request that overlaps another one on
        the same account (e.g., from another client) can get the other request's file, or fail to fetch one. Either way,
        the download is requested again, a few seconds later.
        """
        try:
            requested = {int(i) for i in pm_property_ids}
        except (TypeError, ValueError):
            # ids that aren't numbers can't be compared with the download's, so it's returned unchecked
            return self._request_meter_download(pm_property_ids, start_date, end_date)

        previous = None
        for attempt in range(1, METER_DOWNLOAD_ATTEMPTS + 1):
            try:
                content = self._request_meter_download(pm_property_ids, start_date, end_date)
            except _DownloadFailedError as e:
                error = e
            else:
                download = _inspect_download(content, start_date, end_date)
                if download is None:
                    # a format that can't be checked
                    return content
                total, ids, in_range, _ = download
                # A download that lists every requested property, with readings within the dates, is the requested one.
                # But properties without meters aren't listed, and Portfolio Manager leaves out ids that aren't in the
                # account, so otherwise it's the requested one only if another attempt gives the same rows. One with more
                # properties is another's
                if in_range and ids <= requested and total <= len(requested) and (ids == requested or download == previous):
                    return content
                previous = download
                error = PMError("Portfolio Manager returned another request's custom download from this account; try again.")
            if attempt < METER_DOWNLOAD_ATTEMPTS:
                # with jitter, so that overlapping requests stop overlapping
                time.sleep(5 * attempt + secrets.randbelow(5000) / 1000)
        raise error

    def _request_meter_download(self, pm_property_ids, start_date, end_date):
        """returns a new Portfolio Manager custom download of the properties' meters, which isn't checked"""
        # login if needed
        if not self.authenticated_headers:
            self.login_and_set_cookie_header()

        # Get the csrf
        response = requests.get(
            "https://portfoliomanager.energystar.gov/pm/property/createCustomDownload/loadPage/maxPropertiesWithinLimit/true",
            headers=self.authenticated_headers,
            allow_redirects=True,
            timeout=300,
        )
        csrf_header = re.findall('(?<=meta name="_csrf_header" content=")(.*)(?="/>)', response.text)[0]
        csrf_token = re.findall('(?<=meta name="_csrf" content=")(.*)(?="/>)', response.text)[0]

        def get_newest_notifications():
            # newest first: accounts with more than one page of notices would otherwise never see the new download
            try:
                response = requests.post(
                    "https://portfoliomanager.energystar.gov/pm/notifications.json",
                    headers={
                        **self.authenticated_headers,
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                        csrf_header: csrf_token,
                    },
                    timeout=300,
                    data='{"page":1,"pageSize":100,"sort":{"column":"CREATE_DATE","ascending":false},"type":"Notices"}',
                )
            except requests.exceptions.SSLError as e:
                raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
            if not response.status_code == status.HTTP_200_OK:
                raise PMError("Unsuccessful response from report template rows query; aborting.")
            return response.json()["result"]["items"]

        # The notice ids aren't necessarily in order, so the new download is the one with an id not seen here
        existing_ids = {n["id"] for n in get_newest_notifications()}

        # create custom download
        response = requests.post(
            "https://portfoliomanager.energystar.gov/pm/property/createCustomDownloadSubmit/",
            headers={
                **self.authenticated_headers,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br, zstd",
                "Content-Type": "application/x-www-form-urlencoded",
                csrf_header: csrf_token,
            },
            data={
                "_aggregateMeter": "on",
                "_energyMeter": "on",
                "_energyMeterEntries": "on",
                "_meterEntries": "on",
                "_meterType": "on",
                "_propertyIds": "on",
                "energyMeter": "true",
                "energyMeterEntries": "true",
                "includeInactiveMeters": "true",
                "includeUnassociatedMeters": "false",
                "meterEntries": "true",
                "meterType": "true",
                "selectionType": "MULTIPLE",
                "selectedPropertyIdsAsString": pm_property_ids,
                "customDownloadStartDate": start_date.strftime("%m/%d/%Y"),
                "customDownloadEndDate": end_date.strftime("%m/%d/%Y"),
            },
            stream=True,
            timeout=300,
        )

        # Now we need to wait while the report is being generated
        download_notification = None
        for _ in range(24):
            download_notification = next(
                (
                    n
                    for n in get_newest_notifications()
                    if n["id"] not in existing_ids and n["notificationTypeCode"]["code"] == "CUSTOMPORTFOLIODOWNLOAD"
                ),
                None,
            )
            if download_notification:
                break
            time.sleep(5)

        if not download_notification:
            raise PMError("custom report not generated successfully; aborting.")

        # Finally we can download the generated report
        try:
            response = requests.get(
                f"https://portfoliomanager.energystar.gov/pm{download_notification['notificationParameters'][1]['url']}",
                headers=self.authenticated_headers,
                timeout=300,
            )
        except requests.exceptions.SSLError as e:
            raise PMError("SSL Error in Portfolio Manager Query; check VPN/Network/Proxy.") from e
        except requests.exceptions.RequestException as e:
            # e.g., an interrupted download, while another request regenerated the file
            raise _DownloadFailedError(f"Couldn't download the generated report: {e}") from e
        if response.status_code != status.HTTP_200_OK:
            error_message = "Unsuccessful response from GET trying to download generated report;"
            error_message += f"Returned with a status code = {response.status_code};"
            raise _DownloadFailedError(error_message)

        return response.content

    def _parse_properties_v1(self, xml):
        """Parse the XML (in dict format) response from the ESPM API and return a list of
        properties. This version was implemented prior to 02/13/2023

        Args:
            xml (dict): content to be parsed

        Returns:
            (valid, properties): success and list of properties, or failure and error message
        """
        try:
            possible_properties = xml["report"]["informationAndMetrics"]["row"]
            if isinstance(possible_properties, list):
                properties = possible_properties
            elif isinstance(possible_properties, dict):
                properties = [possible_properties]
            else:  # OrderedDict hints that a 'preview' report was generated, anything else is an unhandled case
                _log.debug(f"Property list was not a list...was a preview report template used on accident?: {possible_properties!s}")
                return False, "Property list was not a list...was a preview report template used on accident?"
        except (KeyError, TypeError):
            _log.debug(f"Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?: {xml!s}")
            return False, "Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?"

        return True, properties

    def _parse_properties_v2(self, xml):
        """Parse the XML (in dict format) response from the ESPM API and return a list of
        properties. This version was implemented after 02/13/2023

        Args:
            xml (dict): content to be parsed

        Returns:
            (valid, return_data): success and list of properties, or failure and error message
        """

        def _flatten_property_metrics(pm):
            """convert the property metrics into a flat dictionary and type case the nils"""
            data = {}
            for metric in pm["metric"]:
                if isinstance(metric["value"], dict) and metric["value"]["@xsi:nil"] == "true":
                    data[metric["@name"]] = None
                    continue

                # all other values are treated as strings. Eventually SEED will type cast
                # these values.
                data[metric["@name"]] = metric["value"]
            return data

        return_data = []
        try:
            possible_properties = xml["reportData"]["informationAndMetrics"]["propertyMetrics"]
            if isinstance(possible_properties, list):
                properties = possible_properties
            elif isinstance(possible_properties, dict):
                properties = [possible_properties]
            else:  # OrderedDict hints that a 'preview' report was generated, anything else is an unhandled case
                _log.debug(f"Property list was not a list...was a preview report template used on accident?: {possible_properties!s}")
                return False, "Property list was not a list...was a preview report template used on accident?"

            for p in properties:
                return_data.append(_flatten_property_metrics(p))
        except (KeyError, TypeError):
            _log.debug(f"Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?: {xml!s}")
            return False, "Processed template successfully, but missing keys -- is the report empty on Portfolio Manager?"

        return True, return_data

    def download_url(self, template_id, report_format="XML"):
        """helper method to assemble the download url for a given template id. Default format is XML"""
        return f"{self.DOWNLOAD_REPORT_URL}/{template_id}/{report_format}?testEnv=false&filterResponses=false"

    def download_url_single_report(self, pm_property_id: int) -> str:
        """helper method to assemble the download url for a single property report.

        Args:
            pm_property_id (int): PM Property ID to download

        Returns:
            str: URL
        """
        url = f"{self.DOWNLOAD_SINGLE_PROPERTY_REPORT_URL}/{pm_property_id}/download/{pm_property_id}.xlsx"
        _log.debug(f"ESPM single property download URL is {url}")
        return url
