"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import gzip
import tempfile
import tracemalloc
import zipfile
from datetime import UTC, datetime
from io import BufferedReader, BytesIO
from pathlib import Path

import pytest
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils.timezone import make_aware
from lxml import etree

from seed.lib.mcm.cleaners import date_cleaner
from seed.utils.generic import split_model_fields
from seed.utils.strings import titlecase
from seed.utils.time_utils import convert_datestr
from seed.utils.xml import parse_untrusted_xml, read_zip_member, secure_objectify_parser, secure_xml_parser, zip_xml_members


class DummyClass:
    "A simple class that has two fields"

    field_one = "field_one"
    field_two = "field_two"


class TestGenericUtils(TestCase):
    def test_split_model_fields(self):
        """
        Tests splitting a list of field names based on what fields an
        object has.
        """
        f1 = "field_one"
        f2 = "field_two"
        f3 = "no_field_three"
        f4 = "no_field_four"

        obj = DummyClass()

        fields_to_split = [f1, f2, f3, f4]
        obj_fields, non_obj_fields = split_model_fields(obj, fields_to_split)
        self.assertEqual(obj_fields, [f1, f2])
        self.assertEqual(non_obj_fields, [f3, f4])

        fields_to_split = [f1]
        obj_fields, non_obj_fields = split_model_fields(obj, fields_to_split)
        self.assertEqual(obj_fields, [f1])
        self.assertEqual(non_obj_fields, [])

        fields_to_split = [f4]
        obj_fields, non_obj_fields = split_model_fields(obj, fields_to_split)
        self.assertEqual(obj_fields, [])
        self.assertEqual(non_obj_fields, [f4])


class TestTime(TestCase):
    def test_date_conversion(self):
        date = datetime(2016, 7, 15).date()
        self.assertEqual(date_cleaner(date.strftime("%Y-%m-%d")), date)
        # self.assertEqual(convert_datestr(date.strftime("%Y-%m-%d")), date)

        dt = datetime(2016, 7, 15, 12, 30)
        self.assertEqual(convert_datestr(dt.strftime("%Y-%m-%d %H:%M")), dt)

        # with TZ info
        dt = make_aware(datetime(2016, 7, 15, 12, 30), UTC)
        self.assertEqual(convert_datestr(dt.strftime("%Y-%m-%d %H:%M"), True), dt)


class StringTest(TestCase):
    def test_titlecase(self):
        self.assertEqual(titlecase("return_nicely"), "Return Nicely")
        self.assertEqual(titlecase("return_nicely's_home"), "Return Nicely's Home")
        self.assertEqual(titlecase("return nicely's home"), "Return Nicely's Home")
        self.assertEqual(titlecase("3rd_role"), "3rd Role")


class TestXMLUtils(SimpleTestCase):
    def parse(self, xml, parser=None):
        return parse_untrusted_xml(BytesIO(xml), parser or secure_xml_parser(), RuntimeError)

    def test_doctype_is_rejected_before_its_internal_subset_is_parsed(self):
        # parsing this internal subset would fail with a syntax error
        with pytest.raises(RuntimeError, match=r"^XML DTD/DOCTYPE declarations are not allowed$"):
            self.parse(b"<!DOCTYPE r [ <!ATTLIST oops ]><r/>")

    def test_any_doctype_is_rejected(self):
        for xml in (
            b'<!DOCTYPE r SYSTEM "https://example.com/r.dtd"><r/>',
            b'<?xml version="1.0"?><!-- a comment --><!DOCTYPE r><r/>',
            '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE r><r/>'.encode("utf-16"),
        ):
            with self.subTest(xml=xml), pytest.raises(RuntimeError, match="DOCTYPE"):
                self.parse(xml)

    def test_unparsable_xml_raises_the_given_error(self):
        for xml in (b"", b"<r>", gzip.compress(b"<r/>")):
            with self.subTest(xml=xml), pytest.raises(RuntimeError):
                self.parse(xml)

    def test_error_before_the_doctype_stops_the_check(self):
        # given the whole file, libxml2 would parse the internal subset after this comment's error, without the target
        subset = b"".join(b'<!ATTLIST e%d a CDATA "x">' % i for i in range(20000))
        # like an open file, unlike BytesIO, which lxml reads whole
        source = BufferedReader(BytesIO(b"<!-- -- --><!DOCTYPE r [" + subset + b"]><r/>"))
        with pytest.raises(RuntimeError):
            parse_untrusted_xml(source, secure_xml_parser(), RuntimeError)
        assert source.tell() <= 64 * 1024

    def test_xml_is_parsed_with_the_given_parser(self):
        tree = self.parse(b"<r>\n  <a>1</a>\n</r>", secure_xml_parser(remove_blank_text=True))
        assert etree.tostring(tree) == b"<r><a>1</a></r>"
        assert self.parse(b"<r><a>1</a></r>", secure_objectify_parser()).getroot().a == 1

        # from the source's current position
        source = BytesIO(b"junk<r/>")
        source.seek(4)
        assert parse_untrusted_xml(source, secure_xml_parser(), RuntimeError).getroot().tag == "r"

    def test_secure_parsers_do_not_resolve_entities(self):
        with tempfile.TemporaryDirectory() as directory:
            secret = Path(directory) / "secret.txt"
            secret.write_text("SECRET")
            xml = f'<!DOCTYPE r [<!ENTITY e SYSTEM "{secret.as_uri()}"><!ENTITY i "INTERNAL">]><r>A&e;B&i;C</r>'.encode()

            for parser in (secure_xml_parser(), secure_objectify_parser()):
                with self.subTest(parser=parser):
                    text = etree.tostring(etree.fromstring(xml, parser))
                    assert b"SECRET" not in text
                    assert b"INTERNAL" not in text

            with pytest.raises(RuntimeError, match="DOCTYPE"):
                self.parse(xml)

    @staticmethod
    def archive(files, compression=zipfile.ZIP_DEFLATED):
        data = BytesIO()
        with zipfile.ZipFile(data, "w", compression) as archive:
            archive.mkdir("folder.xml")
            for name, content in files.items():
                archive.writestr(name, content)
        return zipfile.ZipFile(data)

    @override_settings(ZIP_UPLOAD_MAX_MEMBERS=2, ZIP_UPLOAD_MAX_MEMBER_SIZE=10, ZIP_UPLOAD_MAX_SIZE=15)
    def test_zip_xml_members(self):
        # only XML files count, and other files can be any size
        archive = self.archive({"a.xml": "<r/>", "b/c.xml": "<r/>", "__MACOSX/._a.xml": "x" * 100, "readme.txt": "x" * 100})
        assert [info.filename for info in zip_xml_members(archive)] == ["a.xml", "b/c.xml"]
        assert zip_xml_members(self.archive({"a.xml": "<r/>"}, zipfile.ZIP_STORED))

        encrypted = self.archive({"a.xml": "<r/>"})
        encrypted.getinfo("a.xml").flag_bits |= 0x1
        strongly_encrypted = self.archive({"a.xml": "<r/>"})
        strongly_encrypted.getinfo("a.xml").flag_bits |= 0x40
        # files that point at the same data, which each would decompress again
        overlapping = self.archive({"a.xml": "<r/>", "b.xml": "<r/>"})
        overlapping.getinfo("b.xml").header_offset = overlapping.getinfo("a.xml").header_offset
        for archive, message in (
            (self.archive({"readme.txt": "x"}), "no XML files"),
            (self.archive({"a.xml": "", "b.xml": "", "c.xml": ""}), "more than 2 XML files"),
            (self.archive({"a.xml": "<r>12345</r>"}), "a.xml is larger than 10 bytes uncompressed"),
            (self.archive({"a.xml": "<r>123</r>", "b.xml": "<r>123</r>"}), "XML files are larger than"),
            # zipfile can't limit how much bzip2, LZMA, or Zstandard decompress at once
            (self.archive({"a.xml": "<r/>"}, zipfile.ZIP_BZIP2), "a.xml is encrypted or compressed with an unsupported method"),
            (encrypted, "a.xml is encrypted"),
            (strongly_encrypted, "a.xml is encrypted"),
            (overlapping, "overlapping files"),
        ):
            with self.subTest(message=message), pytest.raises(zipfile.BadZipFile, match=message):
                zip_xml_members(archive)

    def test_read_zip_member_reads_no_more_than_the_declared_size(self):
        archive = self.archive({"a.xml": b"<r/>", "big.xml": bytes(16 * 1024 * 1024)})
        assert read_zip_member(archive, archive.getinfo("a.xml")) == b"<r/>"

        # ZipFile.read would decompress all 16 MB before it checked the declared size
        info = archive.getinfo("big.xml")
        info.file_size = 100
        tracemalloc.start()
        try:
            with pytest.raises(zipfile.BadZipFile, match="Bad CRC-32"):
                read_zip_member(archive, info)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert peak < 1024 * 1024

    def test_read_zip_member_of_corrupt_data(self):
        data = BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a.xml", b"<r>" * 1000)
        corrupt = bytearray(data.getvalue())
        # overwrite the start of the deflate data, after the 30-byte local header and the file name
        corrupt[35:55] = b"\xff" * 20
        archive = zipfile.ZipFile(BytesIO(bytes(corrupt)))
        with pytest.raises(zipfile.BadZipFile, match=r"^a\.xml: "):
            read_zip_member(archive, archive.getinfo("a.xml"))
