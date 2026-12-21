"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import locale
import os
import struct
import tempfile
import zipfile
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import openpyxl
import pandas as pd
import pytest
from django.test import TestCase
from openpyxl.utils.datetime import CALENDAR_MAC_1904

from seed.lib.mcm.reader import MCMParser, SheetDoesNotExistError, _read_sheet, excel_first_row, excel_sheet_names


class CSVParserTest(TestCase):
    def setUp(self):
        file_path = f"{os.path.dirname(os.path.abspath(__file__))}/test_data/test_csv.csv"
        self.file = open(file_path, encoding="utf-8")  # noqa: SIM115
        self.parser = MCMParser(self.file)

    def tearDown(self) -> None:
        self.file.close()

    def test_it_has_a_data_property(self):
        expectation = [
            {
                "column 1": "1",
                "column 2": "2",
                "column 3": "3",
                "column 4": "4",
                "column 5": "5",
                "column 6": "6",
            },
            {
                "column 1": "7",
                "column 2": "8",
                "column 3": "9",
                "column 4": "10",
                "column 5": "11",
                "column 6": "12",
            },
        ]

        # have to convert the CSV's DictReader into a list of regular dicts to compare
        data = [dict(row) for row in self.parser.data]
        self.assertEqual(data, expectation)

    def test_it_has_a_headers_property(self):
        expectation = [
            "column 1",
            "column 2",
            "column 3",
            "column 4",
            "column 5",
            "column 6",
        ]

        self.assertEqual(self.parser.headers, expectation)

    def test_it_has_a_num_columns_property(self):
        self.assertEqual(self.parser.num_columns(), 6)

    def test_it_has_a_first_five_rows_property(self):
        expectation = [
            "|#*#|".join([str(i) for i in range(1, 7)]),
            "|#*#|".join([str(i) for i in range(7, 13)]),
        ]

        self.assertEqual(self.parser.first_five_rows, expectation)


class CSVMissingHeadersParserTest(TestCase):
    def setUp(self):
        file_path = f"{os.path.dirname(os.path.abspath(__file__))}/test_data/test_missing_headers.csv"
        self.file = open(file_path, encoding="utf-8")  # noqa: SIM115
        self.parser = MCMParser(self.file)

    def tearDown(self) -> None:
        self.file.close()

    def test_it_has_a_data_property(self):
        expectation = [
            {
                "column 1": "1",
                "column 2": "2",
                "SEED Generated Header 1": "3",
                "column 4": "4",
                "SEED Generated Header 2": "5",
                "column 6": "6",
            },
            {
                "column 1": "7",
                "column 2": "8",
                "SEED Generated Header 1": "9",
                "column 4": "10",
                "SEED Generated Header 2": "11",
                "column 6": "12",
            },
        ]

        # have to convert the csvs DictReader into a list of regular dicts to compare
        data = [dict(row) for row in self.parser.data]
        self.assertEqual(data, expectation)

    def test_it_has_a_headers_property(self):
        expectation = [
            "column 1",
            "column 2",
            "SEED Generated Header 1",
            "column 4",
            "SEED Generated Header 2",
            "column 6",
        ]

        self.assertEqual(self.parser.headers, expectation)

    def test_it_has_a_num_columns_property(self):
        self.assertEqual(self.parser.num_columns(), 6)

    def test_it_has_a_first_five_rows_property(self):
        expectation = [
            "|#*#|".join([str(i) for i in range(1, 7)]),
            "|#*#|".join([str(i) for i in range(7, 13)]),
        ]

        self.assertEqual(self.parser.first_five_rows, expectation)


class ExcelParserTest(TestCase):
    data = Path(__file__).parent / "test_data"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    @staticmethod
    def parse(path, sheet_name=None):
        """returns the headers and rows, with each value's type, since True == 1 and 3.0 == 3"""
        # in text mode, like ImportFile.local_file
        with open(path, encoding=locale.getpreferredencoding(False)) as f:
            parser = MCMParser(f, sheet_name=sheet_name)
            return parser.headers, [[(key, type(value), value) for key, value in row.items()] for row in parser.data]

    @staticmethod
    def typed(*rows):
        return [[(key, type(value), value) for key, value in row.items()] for row in rows]

    def workbook(self, *sheets, epoch=None, number_format=None, merge=None):
        workbook = openpyxl.Workbook()
        workbook.remove(workbook.active)
        if epoch:
            workbook.epoch = epoch
        for title, rows in sheets:
            sheet = workbook.create_sheet(title)
            for row in rows:
                sheet.append(row)
            if number_format:
                sheet["A2"].number_format = number_format
            if merge:
                sheet.merge_cells(merge)
        path = self.directory / f"{len(list(self.directory.iterdir()))}.xlsx"
        workbook.save(path)
        return path

    def test_xls_and_xlsx_files_give_the_same_values(self):
        xls = self.parse(self.data / "test_espm.xls")
        self.assertEqual(xls, self.parse(self.data / "test_espm.xlsx"))
        self.assertEqual(len(xls[0]), 250)
        self.assertEqual(xls[1][0][:2], [("Property Id", int, 5487), ("Property Name", str, "Two Franklin Square")])

    def test_values_are_imported_as_xlrd_gave_them(self):
        headers = ["Name", "Count", "Ratio", "Flag", "Date", "Time", "Hours", "Error", "Text"]
        row = [
            "line_x000D_break",
            3,
            1.5,
            True,
            datetime(2024, 1, 2, 3, 4, 5),
            time(6, 7, 8),
            timedelta(hours=36),
            "#N/A",
            "NA",
        ]
        expected = {
            "Name": "line\rbreak",
            "Count": 3,
            "Ratio": 1.5,
            "Flag": 1,
            "Date": "2024-01-02 03:04:05",
            "Time": "1899-12-31 06:07:08",
            "Hours": "1900-01-01 12:00:00",
            "Error": None,
            "Text": "NA",
        }
        # a title row with empty cells comes before the header row, whose headers are trimmed
        rows = [["Title", None], [f"  {headers[0]}  ", *headers[1:]], row]
        self.assertEqual(self.parse(self.workbook(("Sheet", rows))), (headers, self.typed(expected)))

        # durations and times alone count from the start of the workbook's date system
        expected |= {"Time": "1904-01-01 06:07:08", "Hours": "1904-01-02 12:00:00"}
        self.assertEqual(self.parse(self.workbook(("Sheet", rows), epoch=CALENDAR_MAC_1904)), (headers, self.typed(expected)))

    def test_empty_rows_and_columns(self):
        # cells holding "", e.g., from a formula filled down past the data, count as empty
        rows = [["A", "B", ""], [1, 2, ""], ["", "", ""], [3, 4, ""], ["", "", ""], ["", "", ""]]
        expected = (["A", "B"], self.typed({"A": 1, "B": 2}, {"A": "", "B": ""}, {"A": 3, "B": 4}))
        self.assertEqual(self.parse(self.workbook(("Sheet", rows))), expected)

        # in .xls files too, which pandas doesn't trim
        frame = pd.DataFrame(rows, dtype=object)
        with patch("seed.lib.mcm.reader.pd.read_excel", return_value=frame):
            self.assertEqual(_read_sheet(SimpleNamespace(engine="xlrd"), "Sheet"), [["A", "B"], [1, 2], ["", ""], [3, 4]])

        # a merged title wider than the table isn't part of it
        rows = [["Title"], ["A", "B"], [1, 2]]
        self.assertEqual(self.parse(self.workbook(("Sheet", rows), merge="A1:E1")), (["A", "B"], self.typed({"A": 1, "B": 2})))

    def test_dates_outside_excels_range_are_refused(self):
        path = self.workbook(("Sheet", [["Date"], [5487001]]), number_format="yyyy-mm-dd")
        with pytest.raises(ValueError, match=r"^Cannot parse file: .*A2.*outside the limits for dates"):
            self.parse(path)
        with pytest.raises(ValueError, match=r"^Cannot parse file: .*A2.*outside the limits for dates"):
            excel_first_row(path.read_bytes())

    def test_excel_2_files(self):
        # Excel 2.x to 4.x saved bare BIFF streams, without the OLE2 container of later .xls files
        def record(record_type, data):
            return struct.pack("<HH", record_type, len(data)) + data

        def label(row, column, text):
            return record(0x0004, struct.pack("<HH3xB", row, column, len(text)) + text.encode("latin-1"))

        path = self.directory / "excel2.xls"
        path.write_bytes(
            record(0x0009, struct.pack("<HH", 0x0007, 0x0010))  # the beginning of a BIFF2 worksheet
            + record(0x0042, struct.pack("<H", 1252))  # its code page
            + label(0, 0, "Property Id")
            + label(0, 1, "Name")
            + record(0x0003, struct.pack("<HH3xd", 1, 0, 5487))  # a number
            + label(1, 1, "Two Franklin Square")
            + record(0x000A, b"")  # the end
        )
        expected = (["Property Id", "Name"], self.typed({"Property Id": 5487, "Name": "Two Franklin Square"}))
        self.assertEqual(self.parse(path), expected)

    def test_sheets(self):
        path = self.workbook(("First", [["A"], [1]]), ("Second", [["B"], [2]]))
        self.assertEqual(self.parse(path), (["A"], self.typed({"A": 1})))
        self.assertEqual(self.parse(path, "Second"), (["B"], self.typed({"B": 2})))
        with pytest.raises(SheetDoesNotExistError, match=r"^No sheet named <'Third'>$"):
            self.parse(path, "Third")

        self.assertEqual(excel_sheet_names(path), ["First", "Second"])
        self.assertEqual(excel_sheet_names(self.data / "test_espm.xls"), ["DC_ESPM.csv"])
        self.assertEqual(excel_sheet_names(self.data / "test_csv.csv"), [])

    def test_first_row(self):
        # with .xlsx escapes decoded, as the access level importer compares the headers after stripping them
        path = self.workbook(("Empty", []), ("Data", [["A", "B_x000D_"], [1, 2]]))
        self.assertEqual(excel_first_row(path.read_bytes()), ["A", "B\r"])
        self.assertIsNone(excel_first_row(self.workbook(("Empty", [])).read_bytes()))

    def test_other_zip_archives_are_not_spreadsheets(self):
        path = self.directory / "buildingsync.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("building.xml", "<auc:BuildingSync/>")

        self.assertEqual(excel_sheet_names(path), [])
        with pytest.raises(ValueError, match=r"^Cannot parse file: "):
            self.parse(path)
