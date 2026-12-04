"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


class PasswordBaseCharacterQuantityValidator:
    TYPE = ""
    RE = re.compile(r"")
    # Whole sentences per character type, so translations don't have to insert an untranslated type word
    ERROR_MESSAGE = ""
    HELP_TEXT = ""

    def __init__(self, quantity=1):
        self.quantity = quantity

    def validate(self, password, user=None):
        if len(self.RE.findall(password)) < self.quantity:
            raise ValidationError(
                self.ERROR_MESSAGE,
                code=f"password_not_enough_{self.TYPE}",
                params={"quantity": self.quantity, "type": self.TYPE},
            )

    def get_help_text(self):
        return self.HELP_TEXT % {"quantity": self.quantity}


class PasswordUppercaseCharacterValidator(PasswordBaseCharacterQuantityValidator):
    TYPE = "uppercase"
    RE = re.compile(r"[A-Z]")
    ERROR_MESSAGE = _("This password must contain at least %(quantity)d uppercase characters.")
    HELP_TEXT = _("Your password must contain at least %(quantity)d uppercase characters.")


class PasswordLowercaseCharacterValidator(PasswordBaseCharacterQuantityValidator):
    TYPE = "lowercase"
    RE = re.compile(r"[a-z]")
    ERROR_MESSAGE = _("This password must contain at least %(quantity)d lowercase characters.")
    HELP_TEXT = _("Your password must contain at least %(quantity)d lowercase characters.")


class PasswordDigitValidator(PasswordBaseCharacterQuantityValidator):
    TYPE = "numeric"
    RE = re.compile(r"[0-9]")
    ERROR_MESSAGE = _("This password must contain at least %(quantity)d numeric characters.")
    HELP_TEXT = _("Your password must contain at least %(quantity)d numeric characters.")
