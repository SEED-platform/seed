"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import re
from html import unescape

from django.core.exceptions import ValidationError
from django.template import Context
from django.template.backends.django import DjangoTemplates
from django.template.base import render_value_in_context

# A {{ field_name }} placeholder, the only syntax in the email templates that users write. Extra data column names can
# have spaces and punctuation (e.g., "Unit #" or "75% Energy Usage"), but not braces, filters ("|"), or line breaks. The
# name starts and ends with a non-blank character, so the blanks around it can only match one way, and it has no
# braces, so the attempts to match at each "{{" don't overlap: matching stays linear without limiting the name's length
FIELD_NAME = r"[^{}|\s](?:[^{}|\r\n]*[^{}|\s])?"
PLACEHOLDER = re.compile(r"\{\{\s*(" + FIELD_NAME + r")\s*\}\}")
# Any other template syntax: a tag, a comment, or a variable with filters. A "{%" or "{#" that ends a "{{" starts a
# placeholder's name instead, as in {{# of Units}}. CSS's "}}" and "%}" are fine
TEMPLATE_SYNTAX = re.compile(r"(?<!\{)\{[%#]|\{\{(?!\s*" + FIELD_NAME + r"\s*\}\})")
# How many characters the filled-in values may add to each part of an email
MAX_FILLED_LENGTH = 100_000


def validate_placeholders(source):
    """Allow only {{ field_name }} placeholders

    Any user can own an organization and write its email templates, which are filled in during the request. Django's
    tags and filters can take unbounded memory and time there (e.g., `ljust` with a huge width, or nested loops)
    """
    if match := TEMPLATE_SYNTAX.search(source or ""):
        snippet = source[match.start() : match.start() + 40]
        raise ValidationError(f"Only field placeholders are supported. Remove template tags, filters, and comments: {snippet}")


def fill_placeholders(source, values, *, html=False):
    """Replace each {{ field_name }} placeholder with its value as text, escaped if `html`

    `values` are looked up by name, never evaluated, and formatted as Django templates would format them. Unknown fields
    and empty values are blank
    """
    context = Context(autoescape=html)
    filled = 0

    def fill(match):
        nonlocal filled
        # The HTML editors encode the names' text, e.g., "Heating &amp; Cooling" or "&nbsp;Lot Area"
        name = (unescape(match[1]) if html else match[1]).strip()
        # templates written for Django used {{ extra_data.column }}
        value = values.get(name.removeprefix("extra_data."))
        text = "" if value is None else render_value_in_context(value, context)
        filled += len(text)
        if filled > MAX_FILLED_LENGTH:
            raise ValidationError("The email would be too long.")
        return text

    return PLACEHOLDER.sub(fill, source or "")


class BuiltinsOnlyTemplates(DjangoTemplates):
    """Django templates with only the built-in tags and filters

    SEED fills in its email templates' placeholders itself (fill_placeholders), but post_office validates the templates
    and renders queued emails that have a template and a context with this engine. So `{% load %}` can't reach the tag
    libraries of installed apps there (django-extensions' `debugger_tags` filters start pdb), and without loaders,
    `{% include %}` and `{% extends %}` can't read files.
    """

    def get_templatetag_libraries(self, custom_libraries):
        return dict(custom_libraries)
