"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.template.backends.django import DjangoTemplates

# The name of the TEMPLATES engine for templates that users write, such as organization email templates
ENGINE_NAME = "user_templates"


class BuiltinsOnlyTemplates(DjangoTemplates):
    """Django templates with only the built-in tags and filters

    Any user can own an organization and write its email templates, so `{% load %}` must not reach the tag libraries
    of installed apps (an earlier SEED library returned any setting, and django-extensions' `debugger_tags` filters
    start pdb). Configure it without loaders, so `{% include %}` and `{% extends %}` can't read files either.
    """

    def get_templatetag_libraries(self, custom_libraries):
        return dict(custom_libraries)
