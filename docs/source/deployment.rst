Deployment Guide
================

The SEED Platform™ is a server-based web application that people use through a web browser; it is not desktop
software. SEED is intended to be installed on Linux servers, in the cloud (e.g., AWS) or on local hardware. SEED
Platform does not officially support Windows for production deployment. If this is desired, see the Django `notes`_.
For a development environment (including on Windows, through WSL 2), see :doc:`getting_started`.

.. _notes: https://docs.djangoproject.com/en/stable/howto/windows/

What SEED Needs
---------------

* The Django application in ``backend/`` (see ``backend/pyproject.toml`` for the dependency versions), which serves
  both the legacy AngularJS UI and the new Angular UI built from ``frontend/``.
* PostgreSQL with the PostGIS and TimescaleDB extensions. The repository's Docker Compose files use the
  ``timescale/timescaledb-ha`` image, which provides both.
* Redis, which is the cache and the Celery message broker.
* A Celery worker for the background tasks.
* Optionally, AWS SES for sending email.

Choosing an Installation Type
-----------------------------

* **Docker Compose (recommended).** The Compose files in the repository root run the web, Celery, PostgreSQL, and
  Redis containers. See "Building and Running Containers for Non-Development" in :doc:`setup_docker`, and set the
  secrets and host names described in :doc:`docker` before the first launch.
* **Kubernetes with Helm.** See :doc:`kubernetes_deployment`. The AWS (EKS) specific steps are marked.
* **Manual installation on a Linux server.** See :doc:`aws` and :doc:`linux`. Docker Compose is still the preferred
  route. PostgreSQL and Redis should come from a managed service or from the repository's Docker images, not be
  installed directly on the host.

AWS is the preferred hosting platform. The guides describe using EC2 (or EKS for Kubernetes), ElastiCache for Redis,
and SES for email; none of these managed services is required. Amazon RDS for PostgreSQL cannot host the SEED
database because it does not offer the TimescaleDB extension that SEED requires. Run PostgreSQL with the
repository's Docker image (for example, on the EC2 instance), or use another PostgreSQL service that provides both
PostGIS and TimescaleDB.

Sizing
------

Sizing depends on how many people use the instance and how much data you load. As a starting point for a small
installation, run all the services on one EC2 instance with Docker Compose:

* **AMI:** Ubuntu Server 64-bit, a currently supported LTS release.
* **Type:** ``m5ad.xlarge`` (4 vCPUs, 16 GiB of memory), which the :doc:`docker` guide suggests for production. The
  `EC2 instance comparison`_ lists AWS pricing.
* **Services:** the web, Celery, PostgreSQL, and Redis containers all run on this one instance.
* **SES (optional):** verify the email senders (or domains) you send from.

.. _EC2 instance comparison: https://instances.vantage.sh/

.. toctree::
    :maxdepth: 2

    aws
    linux
    docker
    kubernetes_deployment

Migrations
----------

Migrations are handles through Django; however, various versions have customs actions for the migrations. See the :doc:`migrations page <migrations>` for more information.

.. _login-rate-limits:

Login Rate Limits and Lockouts
------------------------------

SEED limits login attempts and requests that email an account (password resets and sign-ups) for each client IP
address, and locks out a username at an IP address after repeated failed logins (django-axes). Both count in the
default cache, so use Redis (as the Docker settings do), or each web process counts separately. These environment
variables configure them:

* ``NUM_PROXIES``: the number of proxies in front of SEED, which decides the client IP address. With ``0`` (the
  default), X-Forwarded-For is ignored. The Docker settings default to ``1``, for the bundled nginx.
* ``LOGIN_THROTTLE_RATE``: login attempts per client IP address (default ``30/minute``).
* ``ACCOUNT_EMAIL_THROTTLE_RATE``: password resets and sign-ups per client IP address (default ``10/hour``).
* ``AXES_FAILURE_LIMIT`` and ``AXES_COOLOFF_MINUTES``: failed logins before a lockout (default ``10``), and how long
  it lasts (default ``15``). A successful login clears the count.

An empty rate disables that limit.

``NUM_PROXIES`` must match your deployment. If it's too low, every client appears to have the proxy's address, so
everyone shares one limit and anyone could lock out a user by their email. If it's too high, clients can choose their
address by sending X-Forwarded-For. Each proxy must append the address it received the request from to
X-Forwarded-For (nginx: ``proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;``), and clients must only be
able to reach SEED through the proxies. For example:

* Docker with nothing in front of nginx: ``1`` (the default).
* Docker behind a load balancer, TLS terminator, or CDN that sets X-Forwarded-For: ``2``.
* Hypercorn behind nginx without Docker (see :doc:`linux`): ``1``.
* Kubernetes: a layer 4 load balancer (e.g., a ``LoadBalancer`` service) doesn't set X-Forwarded-For, and may replace
  client addresses. Use an ingress controller that sets X-Forwarded-For, or ``externalTrafficPolicy: Local``.

To unlock a user before the lockout ends, find their IP address in the ``AXES: Locking out`` log message. With Docker,
run ``docker exec seed_web ./manage.py axes_reset_ip_username <ip address> <username>``; on a manual installation, run
``uv run manage.py axes_reset_ip_username <ip address> <username>`` from ``backend/``.

Zip Upload Limits
-----------------

SEED checks the XML files in uploaded zip archives (e.g., of BuildingSync files) against these limits before it reads
them, using their uncompressed sizes. Set these environment variables on the web and Celery containers to change them:

* ``ZIP_UPLOAD_MAX_MEMBERS``: XML files per archive (default ``1000``). This also limits the archive's list of files
  (its central directory) to 2 KB per XML file, 2 MB by default, which leaves room for long names, ``__MACOSX``
  copies, and other files.
* ``ZIP_UPLOAD_MAX_MEMBER_SIZE``: bytes per XML file (default ``104857600``, 100 MB).
* ``ZIP_UPLOAD_MAX_SIZE``: bytes for all of an archive's XML files (default ``524288000``, 500 MB).

The XML files must be stored or deflated (the usual zip compression), without a password. In Docker, nginx also limits
each upload to 75 MB (``client_max_body_size``).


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
    from sentry_sdk.integrations.logging import LoggingIntegration, ignore_logger_for_events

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
    # Django answers requests for hosts that aren't in ALLOWED_HOSTS (e.g., scanners using the server's IP address)
    # with a 400, but logs each one as an error
    ignore_logger_for_events("django.security.DisallowedHost")

To check that events reach Sentry, send one from a shell on the web container (``/sentry-debug/`` is only routed
when ``DEBUG`` is on):

.. code-block:: console

    docker exec seed_web ./manage.py shell -c "import sentry_sdk; sentry_sdk.capture_message('SEED Sentry test')"
