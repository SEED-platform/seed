"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

:description Overrides shared by the test settings (test.py and docker_test.py). Import it last, after local_untracked
"""

import atexit
import shutil
import tempfile

from config.settings.common import REST_FRAMEWORK

# Files that tests upload go to a temporary directory, not backend/media. Forked test processes share it and only the
# parent removes it; spawned ones (Windows and macOS) import the settings again, so each makes and removes its own
MEDIA_ROOT = tempfile.mkdtemp(prefix="seed-test-media-")
atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)

# The cache outlives each test, so rate limits and login lockouts would carry over between tests. Their tests enable them.
# Disabling django-axes also lets the test client's `login()`, which doesn't pass a request, use its backend
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"login": None, "account_email": None, "agent": None}}
AXES_ENABLED = False
# django-axes warns that a local memory cache isn't shared between processes, but each test process has its own data
SILENCED_SYSTEM_CHECKS = ["axes.W001"]
# Tests read documents in the calling thread, with their test database
SEED_AGENT_THREAD_WHEN_EAGER = False
SEED_AGENT_MAX_STREAMS_PER_ORG = 0
# A developer's own limit must not stop the tests' agent
SEED_AGENT_MONTHLY_BUDGET_USD = None
# Each test's model server answers anew (the cache would carry one test's answer into the next)
SEED_AGENT_STATUS_CACHE_SECONDS = 0
