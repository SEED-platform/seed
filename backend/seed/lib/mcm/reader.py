"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The Reader module is intended to contain only code which reads data
out of CSV files. Fuzzy matches, application to data models happens
elsewhere.
"""

import json
import logging
import math
import mmap
import operator
import re
import warnings
from csv import DictReader, Sniffer
from datetime import date, datetime, time, timedelta
from io import BytesIO

import pandas as pd
import xmltodict
from shapely.geometry import shape
from xlrd import xldate

from seed.data_importer.utils import kbtu_thermal_conversion_factors
from seed.lib.mcm.cleaners import normalize_unicode_and_characters
from seed.utils.xml import EXPAT_WITHOUT_DOCTYPE

# The pandas engines for spreadsheets, by their files' first bytes, as pandas detects them: .xlsx files are zip
# archives, and .xls files are OLE2 compound documents, or BIFF2, BIFF3, or BIFF4 streams (from Excel 2.x to 4.x)
EXCEL_ENGINES = {
    b"PK\x03\x04": "openpyxl",
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": "xlrd",
    b"\x09\x00\x04\x00\x07\x00\x10\x00": "xlrd",
    b"\x09\x02\x06\x00\x00\x00\x10\x00": "xlrd",
    b"\x09\x04\x06\x00\x00\x00\x10\x00": "xlrd",
}
# How dates and times from spreadsheets are imported
EXCEL_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
# A character escaped in an .xlsx file's text, e.g., _x000D_ for a carriage return
XLSX_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")

ROW_DELIMITER = "|#*#|"
SEED_GENERATED_HEADER_PREFIX = "SEED Generated Header"

_log = logging.getLogger(__name__)


def clean_fieldnames(fieldnames):
    """
    Fixes header fieldnames.

    - turns unicode to ASCII
    - replaces empty fieldnames with generated ones

    :param fieldnames: iterable, sequence of headers
    :return: tuple, (list, bool), first item is a list of cleaned headers, second item is a boolean indicating if any headers were generated
    """
    num_generated_headers = 0
    new_fieldnames = []
    for fieldname in fieldnames:
        new_fieldname = normalize_unicode_and_characters(fieldname)
        if fieldname == "":
            num_generated_headers += 1
            new_fieldname = f"{SEED_GENERATED_HEADER_PREFIX} {num_generated_headers}"

        new_fieldnames.append(new_fieldname)
    return new_fieldnames, num_generated_headers > 0


def excel_engine(contents):
    """returns the pandas engine that reads an .xls or .xlsx file, or None for other files (e.g., CSV)

    :param contents: the file's contents, or at least its first 8 bytes
    """
    return next((engine for signature, engine in EXCEL_ENGINES.items() if contents[: len(signature)] == signature), None)


def excel_first_row(contents):
    """returns the first row of the first sheet with data in an .xls or .xlsx file, or None if every sheet is empty

    Raises ValueError for a file that can't be read, e.g., one that is corrupt or has a date outside Excel's range.

    :param contents: bytes, the file's contents
    """
    try:
        with pd.ExcelFile(BytesIO(contents), engine=excel_engine(contents)) as workbook:
            for sheet_name in workbook.sheet_names:
                if rows := _read_sheet(workbook, sheet_name):
                    return rows[0]
    except Exception as e:
        raise ValueError(f"Cannot parse file: {e}") from e
    return None


def _unescape(match):
    return chr(int(match[1], 16))


def _read_sheet(workbook, sheet_name):
    """returns a sheet's cell values by row, all padded to the same length, with "" for empty cells

    Trailing rows and columns of empty cells, or of cells holding "" (e.g., from a formula), are left out.

    :param workbook: pd.ExcelFile
    :param sheet_name: str
    :returns: list of lists
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        # keep each cell's value, without guessing the columns' types or reading text such as "NA" as missing
        rows = pd.read_excel(workbook, sheet_name=sheet_name, header=None, dtype=object, na_filter=False).to_numpy().tolist()
    # openpyxl reads a date outside Excel's range as an error, with a warning for each cell, where xlrd refused the file
    if out_of_range := next((w for w in caught if "outside the limits for dates" in str(w.message)), None):
        raise ValueError(str(out_of_range.message))

    # openpyxl leaves the characters that .xlsx files escape in text, such as _x000D_ for a carriage return
    if workbook.engine == "openpyxl":
        rows = [[XLSX_ESCAPE.sub(_unescape, value) if isinstance(value, str) else value for value in row] for row in rows]

    # pandas leaves these out of .xlsx files only
    while rows and all(value == "" for value in rows[-1]):
        rows.pop()
    width = max((next((j for j in range(len(row), 0, -1) if row[j - 1] != ""), 0) for row in rows), default=0)
    return [row[:width] for row in rows]


def excel_sheet_names(path):
    """returns the sheet names of an .xls or .xlsx file, or [] for other files (e.g., CSV) and unreadable ones

    :param path: the file's path
    """
    with open(path, "rb") as f:
        engine = excel_engine(f.read(8))
    if engine is None:
        return []
    try:
        with pd.ExcelFile(path, engine=engine) as workbook:
            return workbook.sheet_names
    except Exception:
        # e.g., a zip archive that isn't a spreadsheet, such as one of BuildingSync files
        return []


class SheetDoesNotExistError(Exception):
    """Exception when parsing an Excel workbook and the specified sheet does not exist"""


class GreenButtonParser:
    """
    This class accepts GreenButton data in XML format.

    It's expected that XML contains a 'feed' tag at the root that contains 4
    ordered 'entry' tags:
        1) Should contain Kind/Energy Type
        2) Not used but typically contains property information
        3) Should contain Unit and order of 10 information
        4) Should contain readings with start epoch times and second duration

    UPDATE 9/19/2024: The XML file sometimes contains additional 'feed' tags and
    information. Parsing no longer assumes the location of each particular entry type
    and instead searches for the correct ones
    """

    def __init__(self, xml_file):
        self._xml_file = xml_file
        self._cache_data = None

        # Codes taken from https://bedes.lbl.gov/sites/default/files/Green%20Button%20V0.7.2%20to%20BEDES%20V2.1%20Mapping%2020170927.pdf
        self.kind_codes = {
            0: "Electric - Grid",  # listed as 'electricity'
            1: "Natural Gas",  # listed as 'gas'
        }
        self.uom_codes = {
            31: "J",
            42: "cubic meters",  # listed as 'm3'
            72: "Wh",
            119: "cf",  # listed as 'ft3'
            132: "Btu",  # listed as 'btu'
            169: "therms",  # listed as 'therm'
        }
        self.power_of_ten_codes = {
            -12: "p",  # Pico: 10^-12
            -9: "n",  # Nano: 10^-9
            -6: "micro",  # Micro: 10^-6
            -3: "m",  # Milli: 10^-3
            -1: "d",  # Deci: 10^-1
            0: "",  # N/A
            1: "da",  # Deca: 10^1
            2: "h",  # Hecto: 10^2
            3: "k",  # Kilo: 10^3
            6: "M",  # Mega: 10^6
            9: "G",  # Giga: 10^9
            12: "T",  # Tera: 10^12
        }

        # US factors work for CAN factors as this is only used to find valid unit types for a given energy type
        self._thermal_factors = kbtu_thermal_conversion_factors("US")

        # These are the valid unit prefixes found in thermal conversions
        self.thermal_factor_prefixes = {
            "k": 3,
            "M": 6,
            "G": 9,
            "c": 2,
        }

    @property
    def data(self):
        """
        Reads the sections of the GreenButton XML file to parse and reformat
        the data as needed by the MetersParser.

        If a valid type and unit could not be found, an empty list is returned.
        """
        if self._cache_data is None:
            self._cache_data = []
            xml_string = self._xml_file.read()
            raw_data = xmltodict.parse(xml_string, expat=EXPAT_WITHOUT_DOCTYPE, disable_entities=True)

            # we don't know which "entry" the interval data is in
            feed = raw_data.get("feed")
            r_entries = feed.get("entry") if isinstance(feed, dict) else None
            if not r_entries:
                raise ValueError("The file is not a Green Button feed")
            # find the interval reading entry
            for readings_entry in r_entries:
                try:
                    readings = readings_entry["content"]["IntervalBlock"]["IntervalReading"]
                    if len(readings) > 0:
                        # this is the right one
                        # grab the first <link>, which should be the "self"
                        links = readings_entry["link"]
                        # this is either an OrderedDict or a List
                        if not isinstance(links, list):
                            links = [links]

                        href = links[0]["@href"]
                        source_id = re.sub(r"/v./", "", href)

                        # pass in the reading ID to determining meter_type etc.
                        res = re.findall(r"MeterReading/\d*", href)
                        meter_reading = None
                        if res:
                            meter_reading = res[0]

                        meter_type, unit, multiplier = self._parse_type_and_unit(raw_data, meter_reading)

                        if meter_type and unit:
                            self._cache_data = [
                                {
                                    "start_time": int(reading["timePeriod"]["start"]),
                                    "source_id": source_id,
                                    "duration": int(reading["timePeriod"]["duration"]),
                                    "Meter Type": meter_type,
                                    "Usage Units": unit,
                                    "Usage/Quantity": float(reading["value"]) * multiplier,
                                }
                                for reading in readings
                            ]
                        break
                except Exception:  # noqa: S110
                    pass

        return self._cache_data

    def _parse_type_and_unit(self, raw_data, meter_reading):
        """
        Parses raw XML to read the kind and uom/powerOfTenMultiplier. Using
        those, an attempt is made to validate the type and unit as a combination
        that the application accepts.

        Then, if the type and unit are parsable and valid, they are returned,
        otherwise, None is returned as applicable.
        """
        r_entries = raw_data["feed"]["entry"]
        # kind entry is not necessarily the first one. Find the right now
        meter_type = None
        for reading_entry in r_entries:
            try:
                kind = reading_entry["content"]["UsagePoint"]["ServiceCategory"]["kind"]
                meter_type = self.kind_codes.get(int(kind), None)
            except Exception:  # noqa: S110
                pass

        if meter_type is None:
            return None, None, 1

        # UOM entry determined from MeterReading type (there could be more than 1)
        # first find the 'feed' entry with "MeterReading" matching the meter_reading passed in
        reading_type = None
        for reading_entry in r_entries:
            try:
                reading_entry["content"]["MeterReading"]
                links = reading_entry["link"]
                # this is either an OrderedDict or a List
                if not isinstance(links, list):
                    links = [links]

                # grab the first (self) href
                href = links[0]["@href"]

                # check the first element to make sure that it matches
                if href.endswith(meter_reading):
                    # we're in the right section. Now look for the reading type
                    for link in links:
                        if "ReadingType" in link["@href"]:
                            reading_type = link["@href"]

            except Exception:  # noqa: S110
                pass

        # if no reading_type, return
        if reading_type is None:
            return meter_type, None, 1

        # now find the right uom based on reading type
        uom = None
        resulting_unit = None
        multiplier = None
        raw_base_unit = None
        power_of_ten_multiplier = None

        for reading_entry in r_entries:
            try:
                uom_entry = reading_entry["content"]["ReadingType"]
                links = reading_entry["link"]
                # this is either an OrderedDict or a List
                if not isinstance(links, list):
                    links = [links]
                for link in links:
                    if reading_type in link["@href"]:
                        # got the right one
                        uom = uom_entry["uom"]
                        raw_base_unit = self.uom_codes.get(int(uom), "")
                        power_of_ten_multiplier = int(uom_entry["powerOfTenMultiplier"])
                        resulting_unit, multiplier = self._parse_valid_unit_and_multiplier(
                            meter_type, power_of_ten_multiplier, raw_base_unit
                        )
            except Exception:  # noqa: S110
                pass

        return meter_type, resulting_unit, multiplier

    def _parse_valid_unit_and_multiplier(self, meter_type, power_of_ten_multiplier, raw_base_unit):
        """
        Parses valid/accepted unit and multiplier using the given type and raw
        base unit. The powerOfTenMultiplier is used to find the raw unit prefix
        which is used along with the raw base unit to try to accomplish this.

        The 3 scenarios accounted for are the following in order:
        - prefix and base == valid unit (or "starts with")
        - base == valid unit
        - base similar to a valid unit

        In the first scenario, no multiplier is needed since the provided readings
        are already given in a unit that's understood by the application.

        In the second scenario, the multiplier is generated directly from the
        powerOfTenMultiplier without any adjustments.

        In the last scenario, the multiplier is generated directly from the
        powerOfTenMultiplier with an adjustment made to convert the readings
        into a unit understood by the application.

        If none of these scenarios return a validated unit, None, 1 is returned.
        """
        valid_units_for_type = self._thermal_factors[meter_type].keys()

        raw_prefix_unit = self.power_of_ten_codes.get(power_of_ten_multiplier, None)
        raw_full_unit = f"{raw_prefix_unit}{raw_base_unit}"

        # Check if the raw full unit is an exact match (or left match) with a known valid unit
        exact_match_full_unit = next((key for key in valid_units_for_type if key.startswith(raw_full_unit)), None)
        if exact_match_full_unit is not None:
            return exact_match_full_unit, 1

        # Check if just the base unit is an exact match with a known valid unit
        base_unit_only_match = next((key for key in valid_units_for_type if raw_base_unit == key), None)
        if base_unit_only_match is not None:
            multiplier = 10 ** (power_of_ten_multiplier)
            return base_unit_only_match, multiplier

        # Check if just the base unit is similar to a known valid unit
        approx_match_base_unit = next((key for key in valid_units_for_type if raw_base_unit in key), None)
        if approx_match_base_unit is not None:
            # this assumes the prefix is one character long
            factor_prefix = approx_match_base_unit[0]

            # an exact match is expected for factor_prefix - if not, this should error
            multiplier = 10 ** (power_of_ten_multiplier - self.thermal_factor_prefixes[factor_prefix])

            return approx_match_base_unit, multiplier

        return None, 1


class GeoJSONParser:
    def __init__(self, json_file, display_name_lookup):
        raw_data = json.load(json_file)
        features = raw_data.get("features")
        raw_column_names = features[0].get("properties").keys()
        self.display_name_lookup = display_name_lookup

        # add in the property footprint to the headers/columns, avoiding duplicates
        self.headers = [self._display_name(col) for col in raw_column_names]
        if not (footprint_key := self._footprint_key(raw_column_names)):
            self.headers.append("Property Footprint")
            footprint_key = "Property Footprint"

        self.column_translations = {col: self._display_name(col) for col in raw_column_names}
        self.first_five_rows = [self._capture_row(feature) for feature in features[:5]]

        self.data = []
        for feature in features:
            properties = feature.get("properties")

            entry = {self.column_translations.get(k, k): v for k, v in properties.items()}
            entry[footprint_key] = self._get_bounding_box(feature)

            self.data.append(entry)

    def _display_name(self, col):
        # Returns found display name or a string with capitalized words and underscores removed
        snake_case_col = re.sub(r"\s+", "_", col.lower())
        return self.display_name_lookup.get(snake_case_col) or snake_case_col.replace("_", " ").title()

    def _get_bounding_box(self, feature):
        if existing_footprint := self._existing_footprint(feature):
            return existing_footprint

        geometry = feature.get("geometry", {})
        if "coordinates" in geometry:
            parsed_geometry = shape(geometry)
        elif geometries := geometry.get("geometries"):
            parsed_geometry = shape(geometries[0])
        else:
            return "POLYGON EMPTY"

        return parsed_geometry.wkt if not parsed_geometry.is_empty else "POLYGON EMPTY"

    def _footprint_key(self, keys):
        return "property_footprint" if "property_footprint" in keys else "Property Footprint" if "Property Footprint" in keys else None

    def _existing_footprint(self, feature):
        properties = feature.get("properties", {})
        footprint_key = self._footprint_key(properties.keys())
        existing_footprint = properties.get(footprint_key, "")
        if isinstance(existing_footprint, str) and existing_footprint.startswith("POLYGON"):
            return existing_footprint

    def _capture_row(self, feature):
        stringified_values = [str(value) for value in feature.get("properties").values()]
        if not self._existing_footprint(feature):
            stringified_values += ["Property Footprint - Not Displayed"]
        return "|#*#|".join(stringified_values)

    def num_columns(self):
        return len(self.headers)


class ExcelParser:
    """MS Excel (.xls, .xlsx) file parser for MCMParser

    pandas reads .xls files with xlrd, and .xlsx files with openpyxl. The values are those xlrd 1.2 gave, except that:
    merged cells no longer widen a sheet; cells holding "" (e.g., from a formula) count as empty; and in .xlsx files,
    numbers formatted as only an elapsed unit, such as [h], are dates, as [h]:mm already were.

    usage:
            f = open('data.xls', 'rb')
            reader = MCMParser(f)
            rows = reader.next()
            for row in rows:
                # something with the row dict
            ...
            reader.seek_to_beginning()
            # rows.next() will return the first row
    """

    def __init__(self, excel_file, sheet_name=None, *args, **kwargs):
        self.excel_file = excel_file
        self.rows = self._get_rows(excel_file, sheet_name)
        self.header_row = self._get_header_row(self.rows)
        self.cache_headers = (
            [self.get_value(value, trim_and_clean_strings=True) for value in self.rows[self.header_row]] if self.rows else []
        )
        self.excelreader = self.excel_dict_reader()

    def _get_rows(self, f, sheet_name=None):
        """returns a sheet's cell values by row, all padded to the same length, with "" for empty cells

        :param f: an open file, in binary or text mode
        :param sheet_name: the sheet's name, or None for the first sheet
        :returns: list of lists
        """
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            self.engine = excel_engine(data)
            workbook = pd.ExcelFile(BytesIO(data), engine=self.engine)
        with workbook:
            if sheet_name is None:
                sheet_name = workbook.sheet_names[0]
            elif sheet_name not in workbook.sheet_names:
                raise SheetDoesNotExistError(f"No sheet named <{sheet_name!r}>")

            # the workbook's date system, which starts in 1904 or 1900
            self._datemode = int(workbook.book.datemode == 1 if self.engine == "xlrd" else workbook.book.epoch.year == 1904)
            return _read_sheet(workbook, sheet_name)

    @staticmethod
    def _get_header_row(rows):
        """returns the best guess for the header row: the first one without empty cells, or else the first one

        :param rows: list of lists, from _get_rows
        :returns: index of header row
        """
        return next((i for i, row in enumerate(rows) if "" not in row), 0)

    def get_value(self, value, trim_and_clean_strings=False):
        """Handle different value types for XLS and XLSX.

        :param value: a cell's value from pandas
        :param trim_and_clean_strings: boolean, default False, strip whitespace before and after, remove multiple
            whitespaces within string. Used specifically for headers
        :returns: the value, with dates formatted, as xlrd 1.2 gave it
        """
        if isinstance(value, bool):
            return int(value)

        if isinstance(value, float):
            # If Excel reports an ERROR (typically the #VALUE! or #NAME! in the cell), then return None,
            # otherwise the error code would be saved in SEED incorrectly.
            if math.isnan(value):
                return None
            return int(value) if value.is_integer() else value

        # xlrd read durations (e.g., in [hh]:mm:ss format) and times alone as dates, from the date system's start
        if isinstance(value, timedelta):
            value = xldate.xldate_as_datetime(value / timedelta(days=1), self._datemode)
        if isinstance(value, time):
            value = datetime.combine(date(1904, 1, 1) if self._datemode else date(1899, 12, 31), value)
        if isinstance(value, date):
            return value.strftime(EXCEL_DATETIME_FORMAT)

        if isinstance(value, str):
            if trim_and_clean_strings:
                # remove leading, trailing, and repeated whitespace
                value = " ".join(value.split())
            return normalize_unicode_and_characters(value)

        return value

    def excel_dict_reader(self):
        """returns a generator yielding a dict per row after the header row, keyed by the headers

        :returns: Generator yielding a row as Dict
        """
        return (dict(zip(self.cache_headers, map(self.get_value, row), strict=True)) for row in self.rows[self.header_row + 1 :])

    def seek_to_beginning(self):
        """seeks to the beginning of the file

        Since ``excel_dict_reader`` is in memory, a new one is created. Note: the headers will not be
        parsed again when the excel_dict_reader is loaded
        """
        self.excel_file.seek(0)
        self.excelreader = self.excel_dict_reader()

    def num_columns(self):
        """gets the number of columns for the file"""
        return len(self.cache_headers)

    @property
    def headers(self):
        """return ordered list of clean headers"""
        return self.cache_headers


class CSVParser:
    """CSV (.csv) file parser for MCMParser

    usage:
            f = open('data.csv', 'rb')
            reader = MCMParser(f)
            rows = reader.next()
            for row in rows:
                # something with the row dict
            ...
            reader.seek_to_beginning()
            # rows.next() will return the first row
    """

    def __init__(self, csvfile):
        self.csvfile = csvfile

        # Skip the first line, as csv headers are more likely to have weird
        # character distributions than the actual data.
        self.csvfile.readline()
        # Read a significant chunk of the data to improve the odds of
        # determining the dialect.  MCM is often run on very wide csv files.
        try:
            dialect = Sniffer().sniff(self.csvfile.read(16384))
            if dialect.delimiter != ",":
                _log.warning("CSV file has a non-standard delimiter, converting to 'comma'")
                dialect.delimiter = ","
        except SyntaxError as e:
            raise ValueError("CSV file is not in a format that SEED can interpret. Try converting to XLSX.") from e

        self.csvfile.seek(0)

        fieldnames, generated_headers = clean_fieldnames(DictReader(self.csvfile, dialect=dialect).fieldnames)
        self.has_generated_headers = generated_headers
        self.csvfile.seek(0)  # not positive this is required, but adding it just in case
        self.csvreader = DictReader(self.csvfile, dialect=dialect, fieldnames=fieldnames)

    def seek_to_beginning(self):
        """seeks to the beginning of the file"""
        self.csvfile.seek(0)

        # skip header row
        next(self.csvfile)

    def num_columns(self):
        """gets the number of columns for the file"""
        return len(self.csvreader.fieldnames)

    @property
    def headers(self):
        """original ordered list of headers with leading and trailing spaces stripped"""
        return [entry.strip() for entry in self.csvreader.fieldnames]


class MCMParser:
    """
    This Parser is a wrapper around CSVReader and ExcelParser which matches
    columnar data against a set of known ontologies and separates data
    according to those distinctions.

    Map: mapping the columns to known ontologies, then collating data by these.
    Clean: coerce data according to ontology schema.
    Merge: merging the data from multiple sources into one ontology.

    usage:
            f = open('data.csv', 'rb')
            reader = MCMParser(f)
            rows = reader.next()
            for row in rows:
                # something with the row dict
            ...
            reader.seek_to_beginning()
            # rows.next() will return the first row

    """

    def __init__(self, import_file, sheet_name=None, *args, **kwargs):
        self.reader = self._get_reader(import_file, sheet_name)
        self.seek_to_beginning()

        self.import_file = import_file
        if "matching_func" not in kwargs:
            # Special note, contains expects arguments like the following
            # contains(a, b); tests outcome of ``b in a``
            self.matching_func = operator.contains

        else:
            self.matching_func = kwargs.get("matching_func")

    def _get_reader(self, import_file, sheet_name=None):
        """returns a CSV or XLS/XLSX reader or raises an exception"""
        with mmap.mmap(import_file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if excel_engine(data) is None:
                return CSVParser(import_file)
        try:
            return ExcelParser(import_file, sheet_name)
        except SheetDoesNotExistError:
            raise
        except Exception as e:
            # e.g., a corrupt file, or a zip archive that isn't a spreadsheet
            raise ValueError(f"Cannot parse file: {e}") from e

    def __next__(self):
        """calls the reader's next"""
        # TODO: Do i need to switch between csvreader and excelreader?
        return self.data.__next__()

    def seek_to_beginning(self):
        """calls the reader's seek_to_beginning"""
        if isinstance(self.reader, CSVParser):
            self.data = self.reader.csvreader
        elif isinstance(self.reader, ExcelParser):
            self.data = self.reader.excelreader
        else:
            raise TypeError("Unknown type of parser in MCMParser")

        return self.reader.seek_to_beginning()

    def num_columns(self):
        """returns the number of columns of the file"""
        return self.reader.num_columns()

    @property
    def headers(self):
        """original ordered list of spreadsheet headers that are not cleaned"""
        return self.reader.headers

    @property
    def first_five_rows(self):
        """
        Return the first five rows of the file. This handles items with carriage returns in the
        field.

        :return: list of rows with ROW_DELIMITER
        """
        self.seek_to_beginning()

        validation_rows = []
        for _i in range(5):
            try:
                row = next(self)
                if row:
                    # Trim out the spaces around the keys
                    new_row = {}
                    for k, v in row.items():
                        new_row[k.strip()] = v
                    validation_rows.append(new_row)
            except StopIteration:
                """Less than 5 rows in file"""
                break

        # return the first row of the headers which are cleaned
        first_row = self.headers

        tmp = []
        for r in validation_rows:
            row_arr = []
            for x in first_row:
                row_field = r[x]
                if isinstance(row_field, str):
                    row_field = normalize_unicode_and_characters(r[x])
                else:
                    row_field = str(r[x])
                row_arr.append(row_field.strip())

            tmp.append(ROW_DELIMITER.join(row_arr))

        self.seek_to_beginning()

        return tmp

    @property
    def has_generated_headers(self):
        if hasattr(self.reader, "has_generated_headers"):
            return self.reader.has_generated_headers
        return False
