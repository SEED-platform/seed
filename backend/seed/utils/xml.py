"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Hardened parsers for user-supplied XML. These disable external entity resolution,
DTD loading and network access to prevent XXE and DTD-driven attacks.
"""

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


def has_doctype(tree) -> bool:
    return bool(tree.docinfo.doctype)
