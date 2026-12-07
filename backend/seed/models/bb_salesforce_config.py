"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import logging
import re

from django.db import models

from seed.lib.superperms.orgs.models import Organization

logger = logging.getLogger(__name__)

# The host may only contain DNS name characters, so that URL parsers can't disagree about which host it is
SALESFORCE_API_URL = re.compile(r"https://(?:[a-z0-9-]+\.)+salesforce\.com/services/?", re.ASCII | re.IGNORECASE)


def is_salesforce_api_url(url):
    """Whether `url` is a Salesforce instance's API base URL, e.g., https://example.my.salesforce.com/services

    The org's client secret and access token are sent to this URL, and its responses are shown to org members
    """
    return isinstance(url, str) and SALESFORCE_API_URL.fullmatch(url) is not None


class BBSalesforceConfig(models.Model):
    organization = models.OneToOneField(Organization, on_delete=models.CASCADE, related_name="bb_salesforce_config")
    salesforce_url = models.CharField(blank=True, max_length=128, null=True)
    client_id = models.CharField(blank=True, max_length=128, null=True)
    client_secret = models.TextField(blank=True, null=True)  # Encrypted
