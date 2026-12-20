"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Checks that an uploaded file is what its extension says, so a renamed file is refused before anything reads it.
"""

import codecs

# What the first bytes of a file must be for its extension (a .docx is a zip archive)
SIGNATURES = {"pdf": b"%PDF-", "docx": b"PK\x03\x04"}
TEXT_EXTENSIONS = ("txt", "md", "json", "csv")
TEXT_CHECK_BYTES = 64 * 1024
UTF8_BOM_AND_SPACE = b"\xef\xbb\xbf \t\r\n"


def extension_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def upload_problem(upload, extension: str) -> str:
    """Why an uploaded file isn't what its extension says, or "" when it is. Text files must also be UTF-8."""
    upload.seek(0)
    start = upload.read(TEXT_CHECK_BYTES)
    upload.seek(0)
    if extension in SIGNATURES and not start.startswith(SIGNATURES[extension]):
        return f"The file is not a valid .{extension} file."
    # an XML file opens with its declaration or its first element (a byte order mark and blank space may come before)
    if extension == "xml" and not start.lstrip(UTF8_BOM_AND_SPACE).startswith(b"<"):
        return f"The file is not a valid .{extension} file."
    if extension in TEXT_EXTENSIONS:
        try:
            # the first bytes of a longer file may end inside a character, which is no error
            codecs.getincrementaldecoder("utf-8")().decode(start, final=len(start) < TEXT_CHECK_BYTES)
        except UnicodeDecodeError:
            return f"The file is not a text (UTF-8) .{extension} file."
    return ""
