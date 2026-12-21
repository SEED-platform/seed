General Linux Setup
===================

While Amazon Web Services (`AWS`_) provides the preferred hosting for SEED,
running on a bare-bones Linux server follows a similar setup. Use managed
services or Docker containers for PostgreSQL/PostGIS/TimescaleDB and Redis;
do not install those services directly on the host.

**SEED** is a `Django project`_ and Django's documentation
is an excellent place for a general understanding of this project's layout.

.. _Django project: https://www.djangoproject.com/

.. _AWS: https://aws.amazon.com/

Prerequisites
^^^^^^^^^^^^^^

Ubuntu Server 24.04 LTS or another currently supported release.

Install the following base packages to run SEED:

.. code-block:: console

    sudo apt-get update
    sudo apt-get install -y curl ca-certificates gdal-bin git nginx

Install `uv`_ and Node.js (24.15 or newer 24.x, or 26 and newer). On Ubuntu 24.04, Django warns about the GDAL
version; see the :ref:`GDAL version note <gdal-version-warning>` in :doc:`aws`.

.. note:: PostgreSQL is still required, but it should be provided by a managed
   service that offers PostGIS and TimescaleDB (Amazon RDS doesn't offer TimescaleDB;
   see :doc:`aws`) or by the repository's Docker image.

.. _linux-docker-services:

Configure Docker Services
^^^^^^^^^^^^^^^^^^^^^^^^^

Install Docker Engine and Docker Compose v2 using `Docker's Ubuntu instructions
<https://docs.docker.com/engine/install/ubuntu/>`_. Then either add your user to the
``docker`` group (Docker's `Linux post-installation steps
<https://docs.docker.com/engine/install/linux-postinstall/>`_) or run the ``docker``
commands below with ``sudo``.

.. _linux-clone:

Clone the **seed** repository from **github**. The clone checks out the default
branch, ``develop``, which includes unreleased changes. For a production server,
check out a release after cloning (``git checkout v<version>`` in ``seed/``) and follow
that version's documentation, since the steps differ between releases.

.. code-block:: console

    $ git clone git@github.com:SEED-platform/seed.git
    $ cd seed

On a server, set your own ``POSTGRES_PASSWORD`` before the first start, since the
database keeps the password it was created with. Put it in a
``docker-compose.override.yml`` in the repository root (see :doc:`docker`):

.. code-block:: yaml

    services:
      db-postgres:
        environment:
          - POSTGRES_PASSWORD=<database password>

Then start the services from the repository root. The development override,
``docker-compose.dev.yml``, also publishes Redis on the host's loopback address for
Django running on the host. Compose only loads ``docker-compose.override.yml`` on its
own when no ``-f`` is given, so it's listed last; leave that ``-f`` out if you didn't
create the file. Use the same password in ``DATABASES`` later on.

.. code-block:: console

    $ docker volume create --name=seed_pgdata
    $ docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.override.yml up -d db-postgres db-redis

The database service uses the repository's configured
``timescale/timescaledb-ha`` image, which includes PostgreSQL with the required
PostGIS and TimescaleDB support. The Redis service uses the repository's
configured Redis image. Local Django connects to those services on
``127.0.0.1:5432`` and ``127.0.0.1:6379``.


Python Dependencies
^^^^^^^^^^^^^^^^^^^

If you use managed services instead of the Docker services above, clone the repository first, as described in
:ref:`Configure Docker Services <linux-clone>`:

.. code-block:: console

    $ git clone git@github.com:SEED-platform/seed.git
    $ cd seed

From the repository root, enter the Django project and sync the Python environment with `uv`_. Run the commands in
the rest of this guide from ``backend/``. On a production server, also run the ``export UV_NO_DEV=1`` line, and set
the variable in your shell profile and in the environment of the Celery and web server processes, so that
``uv sync`` and ``uv run`` leave out the development dependency group.

.. _uv: https://docs.astral.sh/uv/getting-started/installation/

.. code-block:: console

    $ cd backend
    $ export UV_NO_DEV=1  # production servers only
    $ uv sync --frozen


JavaScript Dependencies
^^^^^^^^^^^^^^^^^^^^^^^

With Node 24, ``corepack enable`` provides the pnpm version that each project pins; with Node 26 and newer, install
pnpm another way (see :ref:`JavaScript Dependencies <aws-javascript-dependencies>` in :doc:`aws`). From ``backend/``,
install the libraries for the legacy AngularJS application, then build the new Angular application into
``collected_static/ng-app``, which Django serves at ``/ng-app/``:

.. code-block:: console

    $ pnpm install --frozen-lockfile
    $ pnpm --dir ../frontend install --frozen-lockfile
    $ pnpm --dir ../frontend build

On a production server, install the backend libraries with ``pnpm install --prod --frozen-lockfile --ignore-scripts``
instead, as :doc:`aws` does. The full install also adds the lint and test tools, and Puppeteer's install script
downloads a Chrome build.


Django Database Configuration
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Copy the ``local_untracked.py.dist`` file in the ``config/settings`` directory to
``config/settings/local_untracked.py``, and add a ``DATABASES`` configuration with your database username, password,
host, and port. Point it at the Docker PostgreSQL service above, or at another PostgreSQL server that provides the
PostGIS and TimescaleDB extensions (Amazon RDS doesn't offer TimescaleDB; see :doc:`aws`).

.. code-block:: python

    # Database
    DATABASES = {
        'default': {
            'ENGINE': 'django.contrib.gis.db.backends.postgis',
            'NAME': 'seed',
            'USER': 'seed',
            'PASSWORD': 'super-secret-password',
            'HOST': '127.0.0.1',
            'PORT': '5432',
        }
    }


.. note::

    Other databases could be used such as MySQL, but are not supported
    because SEED depends on PostgreSQL-specific behavior.

In the above database configuration, ``seed`` is the database name created by
the Docker service. If you use managed infrastructure, enter the database name,
user, password, host, and port from that service.

create the database tables and migrations:

.. code-block:: console

    $ uv run manage.py migrate

Cache and Message Broker
^^^^^^^^^^^^^^^^^^^^^^^^

The SEED project relies on `redis`_ for both cache and message brokering, and
is available as an AWS `ElastiCache`_ service or through the repository's
Docker Redis service.

Update the ``CELERY_BROKER_URL``, ``CACHES``, and ``CELERY_RESULT_BACKEND`` settings in ``local_untracked.py``.
Edit the lines that the copied ``local_untracked.py.dist`` already has, so that none of them keeps its placeholder
host. Celery needs the result backend for the chords that run imports and other background jobs.

.. _ElastiCache: https://aws.amazon.com/elasticache/

.. _redis: https://redis.io/


.. code-block:: python

    CELERY_BROKER_URL = 'redis://127.0.0.1:6379/1'
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': CELERY_BROKER_URL,
        }
    }
    CELERY_RESULT_BACKEND = CELERY_BROKER_URL


Creating the initial user
^^^^^^^^^^^^^^^^^^^^^^^^^

create a superuser to access the system. This command doesn't check the password against SEED's password rules, so
choose a strong one:

.. code-block:: console

    $ uv run manage.py create_default_user --username=admin@example.com --organization=example --password='<password>'

Then set the domain that SEED uses for the links in invitation and password reset emails (a host name, not a URL):

.. code-block:: console

    $ uv run manage.py update_site --domain seed.example.org --name SEED


.. note::

    Of course, you need to save this user/password somewhere, since this is what
    you will use to login to the SEED website.

    Every user must be tied to an organization, visit ``/ng-app/profile/admin``
    as the superuser to create parent organizations and add users to them.



Running celery the background task worker
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

`Celery`_ is used for background tasks (saving data, matching, data quality checks, etc.)
and must be connected to the message broker queue. From the ``backend`` directory, ``celery``
can be started:

.. code-block:: console

    $ DJANGO_SETTINGS_MODULE=config.settings.dev uv run celery -A seed worker -l INFO -c 2 --max-tasks-per-child 1000 -EBS django_celery_beat.schedulers:DatabaseScheduler

.. _Celery: https://docs.celeryq.dev/en/stable/


Running the development web server
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Hypercorn can be used directly during development to run the ASGI app on port
8000 and reload when Python files change.

.. code-block:: console

    $ DJANGO_SETTINGS_MODULE=config.settings.dev uv run hypercorn config.asgi:seed --bind 127.0.0.1:8000 --reload


.. _linux-production-web-server:

Running a production web server
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Our recommended web server is Hypercorn sitting behind nginx. Hypercorn is already
included in the SEED Python environment, so there is no separate web server package
to install.

.. note::

    Installs without Docker, including the one in :doc:`aws`, use the ``dev`` settings file
    (``config.settings.dev``, the default for ``manage.py``, Celery, and Hypercorn). For production, it needs
    the overrides below.


Generate static files:

.. code-block:: console

    $ uv run manage.py collectstatic --no-input

It leaves out the lockfiles, package manifests, and other files listed in ``config/staticfiles.py``. Delete any that
earlier commands collected, such as ``collected_static/pnpm-lock.yaml`` and ``collected_static/seed/AGENTS.md``. Don't
add ``--clear``, which also deletes the Angular app's build in ``collected_static/ng-app``.

Update ``config/settings/local_untracked.py``. With ``DEBUG`` off, SEED refuses to start unless ``SECRET_KEY`` is set
to a key of your own. The dev settings also accept any host name, serve media files from a route that only exists with
``DEBUG`` on, and point BETTER and Audit Template at development services, so override those too:

.. code-block:: python

    DEBUG = False
    # e.g., from `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
    SECRET_KEY = '<secret key>'
    ALLOWED_HOSTS = ['seed.example.org']
    # static and media files
    STATIC_ROOT = 'collected_static'
    STATIC_URL = '/static/'
    MEDIA_URL = '/api/v3/media/'
    # production services
    BETTER_HOST = 'https://better.lbl.gov'
    AUDIT_TEMPLATE_HOST = 'https://buildingenergyscore.energy.gov'
    # served over HTTPS by nginx, which passes the scheme in X-Forwarded-Proto
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

SEED's security headers come from its nginx configuration, so start from ``docker/nginx/nginx.conf.template``. It
includes ``seed-security-headers.conf``, ``seed-csp.conf``, and ``seed-proxy.conf`` from ``docker/nginx/``, and
defines the maps that they need, such as ``$csp_for_html``. The template is the Docker image's ``nginx.conf``, so adapt
it for an Ubuntu host:

* Save the adapted template as ``/etc/nginx/nginx.conf``, replacing Ubuntu's, and copy the three ``seed-*.conf`` files
  next to it in ``/etc/nginx/``.
* Change ``user nginx;`` to ``user www-data;`` (the account that Ubuntu's own ``nginx.conf`` uses), and remove
  ``daemon off;`` (Ubuntu's nginx service sets ``daemon on`` itself).
* Change ``error_log /dev/stderr warn;`` and ``access_log /dev/stdout main;`` to log files, such as Ubuntu's
  ``/var/log/nginx/error.log`` and ``/var/log/nginx/access.log``. Under systemd, nginx can't open ``/dev/stdout`` or
  ``/dev/stderr``, so it won't start.
* Remove the ``brotli`` directives and the ``/etc/nginx/modules/*.conf`` include, or install nginx's brotli modules and
  include ``/etc/nginx/modules-enabled/*.conf`` instead.
* Remove ``${NGINX_LISTEN_OPTS}``, which the Docker image fills in, and change the ``/seed/...`` paths to the matching
  absolute paths in your clone's ``backend/`` directory, such as ``/srv/seed/backend/collected_static``. ``www-data``
  must be able to read them, which a clone in a home directory may not allow.
* Serve SEED over HTTPS: browsers don't keep the secure cookies above over plain HTTP, so nobody could log in. Set
  ``server_name`` to your host name, and add a ``listen 443 ssl`` server with a certificate (for example, from Let's
  Encrypt's certbot) and redirect port 80 to it, or terminate TLS at a load balancer in front of nginx (then set
  ``NUM_PROXIES=2``).

Then check the configuration and restart nginx:

.. code-block:: console

    $ sudo nginx -t && sudo systemctl restart nginx

.. warning::

    nginx should receive the requests and pass them to Hypercorn on ``127.0.0.1:8000``. Set ``NUM_PROXIES=1`` in
    Hypercorn's environment (see `Environment Variables`_ below) and have nginx append the client's address to
    X-Forwarded-For, as ``seed-proxy.conf`` does, so that login rate limits and lockouts apply to each client (see
    :ref:`Login Rate Limits and Lockouts <login-rate-limits>`).

Stop the Celery worker and the development Hypercorn server that you started above, and start Celery again so that
it uses these settings. Then, with ``NUM_PROXIES`` in its environment (``1``, or ``2`` behind a load balancer; see
`Environment Variables`_), start Hypercorn on ``127.0.0.1:8000``:

.. code-block:: console

    $ bin/start_hypercorn.sh

Restart Celery and the web server whenever you change ``local_untracked.py`` or their environment, including for the
`Environment Variables`_ and `Mail Services`_ below.




Environment Variables
^^^^^^^^^^^^^^^^^^^^^

SEED reads some settings from environment variables, such as ``SECRET_KEY``, ``JWT_SIGNING_KEY``,
``COOKIE_EXPIRATION`` (the session length in seconds), ``NUM_PROXIES``, and the variables in
:ref:`Login Rate Limits and Lockouts <login-rate-limits>`. Set them in the environment of the Celery and web server
processes, for example in their service configuration; ``~/.bashrc`` only applies to your own interactive shells.
``DEBUG`` is not read from the environment: set it in ``local_untracked.py`` as above.

.. code-block:: bash

    export NUM_PROXIES=1
    export COOKIE_EXPIRATION=1209600


Mail Services
^^^^^^^^^^^^^

AWS SES Service
---------------

In the AWS setup, we can use SES to provide an email service for Django. The service is
configured in the config/settings/local_untracked.py (the copied ``local_untracked.py.dist`` has the AWS settings,
commented out). Use a sender that SES has verified:

.. code-block:: python

    EMAIL_BACKEND = 'django_ses.SESBackend'
    # the From address; the common settings derive the other two from their own default, so set all three
    SERVER_EMAIL = DEFAULT_FROM_EMAIL = PASSWORD_RESET_EMAIL = 'seed@example.org'

Outside Docker, also send the emails that SEED queues through django-post-office (such as the emails to property
owners) with the same backend. The common settings send those to the console:

.. code-block:: python

    from config.settings.common import POST_OFFICE

    POST_OFFICE = {**POST_OFFICE, 'BACKENDS': {'default': EMAIL_BACKEND, 'post_office_backend': EMAIL_BACKEND}}


In general, the following steps are needed to configure SES:

1. Access Amazon SES Console  - `Quickstart <https://docs.aws.amazon.com/ses/latest/DeveloperGuide/quick-start.html>`_
2. Login to Amazon SES Console. Verify which region we are using (e.g., us-east-1)
3. Decide on email address that will be sending the emails and add them to the `SES Verified Emails <https://docs.aws.amazon.com/ses/latest/DeveloperGuide/verify-email-addresses.html>`_.
4. Test that SES works as expected (while in the SES sandbox). Note that you will need to add the sender and recipient emails to the verified emails while in the sandbox.
5. Update the local_untracked.py file or set the environment variables for the docker file.
6. Once ready, move the SES instance out of the sandbox. Following instructions `here <https://docs.aws.amazon.com/ses/latest/DeveloperGuide/request-production-access.html>`_
7. (Optional) Set up Amazon Simple Notification Service (Amazon SNS) to notify you of bounced emails and other issues.
8. (Optional) Use the AWS Management Console to set up Easy DKIM, which is a way to authenticate your emails. Amazon SES console will have the values for SPF and DKIM that you need to put into your DNS.

SMTP service
------------

Many options for setting up your own `SMTP`_ service/server or using other SMTP
third party services are available and compatible including `gmail`_. In Docker, set ``DJANGO_EMAIL_BACKEND`` to
``django.core.mail.backends.smtp.EmailBackend``, along with ``EMAIL_HOST``, ``EMAIL_PORT``, ``EMAIL_HOST_USER``,
``EMAIL_HOST_PASSWORD``, ``EMAIL_USE_TLS`` or ``EMAIL_USE_SSL``, and ``SERVER_EMAIL`` (the From address), for the web
and Celery containers (for example, in ``docker-compose.override.yml``). Outside Docker, set them in
``local_untracked.py``, along with the ``POST_OFFICE`` backends shown for SES above:

.. _SMTP: https://docs.djangoproject.com/en/stable/ref/settings/#email-backend
.. _gmail: https://stackoverflow.com/questions/19264907/python-django-gmail-smtp-setup

.. code-block:: python

    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_HOST = 'smtp.example.org'
    EMAIL_PORT = 587
    EMAIL_HOST_USER = '<user>'
    EMAIL_HOST_PASSWORD = '<password>'
    EMAIL_USE_TLS = True
    # the From address; the common settings derive the other two from their own default, so set all three
    SERVER_EMAIL = DEFAULT_FROM_EMAIL = PASSWORD_RESET_EMAIL = 'seed@example.org'

local_untracked.py
^^^^^^^^^^^^^^^^^^

For a development install, this guide changes these values in the copied ``local_untracked.py.dist``. Edit the
matching lines rather than appending these. A production install also needs the settings in
:ref:`Running a production web server <linux-production-web-server>` and a mail service from
`Mail Services`_.

.. code-block:: python

    # PostgreSQL DB config
    DATABASES = {
        'default': {
            'ENGINE': 'django.contrib.gis.db.backends.postgis',
            'NAME': 'seed',
            'USER': 'seed',
            'PASSWORD': 'super-secret-password',
            'HOST': '127.0.0.1',
            'PORT': '5432',
        }
    }

    CELERY_BROKER_URL = 'redis://127.0.0.1:6379/1'
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': CELERY_BROKER_URL,
        }
    }
    CELERY_RESULT_BACKEND = CELERY_BROKER_URL
