"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Hardened parsers for user-supplied XML. These disable external entity resolution,
DTD loading and network access to prevent XXE and DTD-driven attacks. Also limits on
the zip archives of XML files that users upload.
"""

import contextlib
import os
import struct
import zipfile
import zlib
from types import SimpleNamespace
from xml.parsers import expat

from django.conf import settings
from django.template.defaultfilters import filesizeformat
from lxml import etree, objectify

_HARDENING = {
    "resolve_entities": False,
    "no_network": True,
    "load_dtd": False,
    "dtd_validation": False,
    "huge_tree": False,
}


def secure_xml_parser(remove_blank_text: bool = False) -> etree.XMLParser:
    return etree.XMLParser(remove_blank_text=remove_blank_text, **_HARDENING)


def secure_objectify_parser() -> etree.XMLParser:
    return objectify.makeparser(**_HARDENING)


def _reject_doctype(*args):
    raise ValueError("XML DTD/DOCTYPE declarations are not allowed")


def _expat_parser_without_doctype(*args, **kwargs):
    parser = expat.ParserCreate(*args, **kwargs)
    parser.StartDoctypeDeclHandler = _reject_doctype
    return parser


# pyexpat for xmltodict.parse(expat=...), rejecting a DOCTYPE before its internal subset is parsed: expat gives every
# element the DTD's default attributes, so a few declarations can take gigabytes
EXPAT_WITHOUT_DOCTYPE = SimpleNamespace(ParserCreate=_expat_parser_without_doctype)


class _RootReachedError(Exception):
    """Stops the prolog check at the root element"""


class _PrologCheck:
    """A parser target that rejects a DOCTYPE and stops at the root element's start tag"""

    def doctype(self, *args):
        _reject_doctype()

    def start(self, *args):
        raise _RootReachedError

    def close(self):
        return None


def parse_untrusted_xml(source, parser, error):
    """Parse user-supplied XML with `parser`, raising `error` if it has a DOCTYPE or can't be parsed

    The DOCTYPE is rejected from the prolog before its internal subset is parsed: some declarations, such as many
    ATTLIST defaults, take quadratic time to parse, and none of the parser options skip them. The check feeds the file
    in chunks, since given a whole file, libxml2 parses past an earlier error (e.g., in a comment) without calling the
    target, while feed() raises it.

    :param source: a seekable file object. Not a filename, since libxml2 before 2.15 inflates gzip files that it opens
        by name, and not a StringIO with an encoding declaration, which lxml refuses
    """
    try:
        start = source.tell()
        check = etree.XMLParser(target=_PrologCheck(), **_HARDENING)
        with contextlib.suppress(_RootReachedError):
            while chunk := source.read(64 * 1024):
                # text-mode files give str, which etree.parse also encodes as UTF-8
                check.feed(chunk.encode() if isinstance(chunk, str) else chunk)
            check.close()
        source.seek(start)
        return etree.parse(source, parser)
    # lxml raises ValueError for some sources, and UnicodeDecodeError (a ValueError) comes from text-mode files
    except (etree.XMLSyntaxError, ValueError) as e:
        raise error(str(e)) from e


# the end of central directory record, and the ZIP64 locator and record that precede it in larger archives
_END_RECORD = struct.Struct("<4s4H2LH")
_ZIP64_LOCATOR = struct.Struct("<4sLQL")
_ZIP64_END_RECORD = struct.Struct("<4sQ2H2L4Q")


def _central_directory_size(file):
    """Return the size of the central directory that ZipFile would read, or 0 if there's no end record

    This finds the end records as ZipFile does: the end of central directory record at the end of the file, or else
    the last one in the last 64 KB (the most that a comment can take). If a ZIP64 locator precedes it, the newest
    patch releases of Python use the size in the ZIP64 end record where the locator points, or else just before the
    locator, while older ones use the record just before the locator, or else the end record's own size. So this
    returns the largest size that any of them would use.
    """
    try:
        file_size = file.seek(0, os.SEEK_END)
        tail_start = max(file_size - 0xFFFF - _END_RECORD.size, 0)
        file.seek(tail_start)
        tail = file.read()
        start = len(tail) - _END_RECORD.size
        if start < 0:
            return 0
        if not (tail.startswith(b"PK\x05\x06", start) and tail.endswith(b"\0\0")):
            # ZipFile takes the last signature anywhere in the tail, and can't read one too close to the end
            start = tail.rfind(b"PK\x05\x06")
            if not 0 <= start <= len(tail) - _END_RECORD.size:
                return 0
        size = _END_RECORD.unpack_from(tail, start)[5]
        locator_position = tail_start + start - _ZIP64_LOCATOR.size
        if locator_position < 0:
            return size
        file.seek(locator_position)
        signature, _, record_position, _ = _ZIP64_LOCATOR.unpack(file.read(_ZIP64_LOCATOR.size))
        if signature != b"PK\x06\x07":
            return size
        sizes = [size, 0]
        for i, position in enumerate((locator_position - _ZIP64_END_RECORD.size, record_position)):
            # a position past the end can't hold a record, and seeking to some of them raises OverflowError
            if 0 <= position <= file_size - _ZIP64_END_RECORD.size:
                file.seek(position)
                record = file.read(_ZIP64_END_RECORD.size)
                if len(record) == _ZIP64_END_RECORD.size and record.startswith(b"PK\x06\x06"):
                    sizes[i] = _ZIP64_END_RECORD.unpack(record)[8]
        return max(sizes)
    except OSError:
        return 0


def open_zip(file):
    """Open a zip archive, raising BadZipFile for any that zipfile can't read or whose list of files is too large

    ZipFile reads every entry of the central directory (the archive's list of files) when it opens, before
    zip_xml_members can check any limit, and an upload's worth of tiny entries takes hundreds of MB. So this checks the
    central directory's size first, allowing 2 KB for each XML file that zip_xml_members accepts, with room for long
    names, __MACOSX copies, and other files. ZipFile ignores the number of entries that the end record declares, so
    that isn't checked.

    zipfile raises UnicodeDecodeError for a name marked as UTF-8 that isn't, and NotImplementedError for a zip version
    it doesn't support.

    :param file: a seekable binary file object
    """
    max_size = settings.ZIP_UPLOAD_MAX_MEMBERS * 2048
    if _central_directory_size(file) > max_size:
        raise zipfile.BadZipFile(f"The archive's list of files is larger than {_size(max_size)}")
    try:
        return zipfile.ZipFile(file)
    except (UnicodeDecodeError, NotImplementedError) as e:
        raise zipfile.BadZipFile(f"The archive can't be read: {e}") from e


def zip_xml_members(archive):
    """Return the XML files in a zip archive, raising BadZipFile if there are none or they can't be read within limits

    The limits are checked against the sizes the archive declares, before anything is read. Read the files with
    read_zip_member, which reads no more than that.

    :param archive: zipfile.ZipFile
    """
    members = [info for info in archive.infolist() if not info.is_dir() and ".xml" in info.filename and "__MACOSX" not in info.filename]
    if not members:
        raise zipfile.BadZipFile("The archive has no XML files")
    if len(members) > settings.ZIP_UPLOAD_MAX_MEMBERS:
        raise zipfile.BadZipFile(f"The archive has more than {settings.ZIP_UPLOAD_MAX_MEMBERS} XML files")
    # files that share their data would each decompress it again
    if len({info.header_offset for info in members}) < len(members):
        raise zipfile.BadZipFile("The archive has overlapping files")
    for info in members:
        # zipfile can't limit how much the other methods (e.g., bzip2) decompress at once. The flags are encryption
        # (traditional or strong) and patch data
        if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED} or info.flag_bits & 0x61:
            raise zipfile.BadZipFile(f"{info.filename} is encrypted or compressed with an unsupported method")
        if info.file_size > settings.ZIP_UPLOAD_MAX_MEMBER_SIZE:
            raise zipfile.BadZipFile(f"{info.filename} is larger than {_size(settings.ZIP_UPLOAD_MAX_MEMBER_SIZE)} uncompressed")
    if sum(info.file_size for info in members) > settings.ZIP_UPLOAD_MAX_SIZE:
        raise zipfile.BadZipFile(f"The archive's XML files are larger than {_size(settings.ZIP_UPLOAD_MAX_SIZE)} uncompressed")
    return members


def _size(size):
    # filesizeformat joins the number and unit with a non-breaking space for HTML
    return filesizeformat(size).replace("\xa0", " ")


def read_zip_member(archive, info):
    """Read a file from a zip archive, but no more than its declared size, raising BadZipFile if it's corrupt

    ZipFile.read decompresses up to 2 GB before it cuts the data to the declared size, which can be forged. Reading the
    declared size stops there, and then checks the CRC.

    :param archive: zipfile.ZipFile
    :param info: zipfile.ZipInfo, one of zip_xml_members(archive)
    """
    try:
        with archive.open(info) as f:
            return f.read(info.file_size)
    # a corrupt deflate stream, or crafted headers (e.g., a negative offset, or flags that zipfile doesn't support)
    except (zlib.error, EOFError, NotImplementedError, ValueError, OverflowError, OSError) as e:
        raise zipfile.BadZipFile(f"{info.filename}: {e}") from e
