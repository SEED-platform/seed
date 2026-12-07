"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:description Overrides shared by the test settings (test.py and docker_test.py). Import it last, after local_untracked
"""

from config.settings.common import REST_FRAMEWORK

# The cache outlives each test, so rate limits and login lockouts would carry over between tests. Their tests enable them.
# Disabling django-axes also lets the test client's `login()`, which doesn't pass a request, use its backend
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"login": None, "account_email": None}}
AXES_ENABLED = False
# django-axes warns that a local memory cache isn't shared between processes, but each test process has its own data
SILENCED_SYSTEM_CHECKS = ["axes.W001"]
