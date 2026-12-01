Deployment Guide
================

SEED is intended to be installed on Linux instances in the cloud (e.g., AWS), and on local hardware. SEED Platform does not officially support Windows for production deployment. If this is desired, see the Django `notes`_.

.. _notes: https://docs.djangoproject.com/en/1.7/howto/windows/

.. toctree::
    :maxdepth: 2

    aws
    linux
    docker
    kubernetes_deployment

Migrations
----------

Migrations are handles through Django; however, various versions have customs actions for the migrations. See the :doc:`migrations page <migrations>` for more information.


Monitoring
----------

Sentry
^^^^^^

Sentry can monitor your webservers for any issues. After setting up your Sentry account on sentry.io,
set the SENTRY_DSN environment variable on the web and celery containers for Docker deployments, or add
the following to your local_untracked.py file otherwise.

.. code-block:: python

    import logging

    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn="https://<user>@<key>.ingest.sentry.io/<job>",
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            # Report logged errors as events (as sentry-sdk 2.x did by default) without sending Sentry Logs
            LoggingIntegration(level=None, event_level=logging.ERROR),
        ],

        # Set traces_sample_rate to 1.0 to capture 100%
        # of traces for performance monitoring.
        # We recommend adjusting this value in production.
        traces_sample_rate=1.0,

        # Filter the values of local variables with sensitive names (e.g., password, token, api_key, cookie) out of
        # stack frames, as sentry-sdk 2.x did by default
        data_collection={"stack_frame_variables": {"mode": "denylist", "terms": ["cookie"]}},
    )
