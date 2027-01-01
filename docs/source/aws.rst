=========
AWS Setup
=========

Amazon Web Services (`AWS`_) provides the preferred hosting for the SEED Platform.

**seed** is a `Django Project`_ and Django's documentation is an excellent place for general
understanding of this project's layout.

.. _Django Project: https://www.djangoproject.com/

.. _AWS: https://aws.amazon.com/

.. note:: The recommended ways to deploy SEED on AWS are Docker Compose on an EC2 instance (see :doc:`docker`) and
   Kubernetes (see :doc:`kubernetes_deployment`). This page describes installing SEED directly on a Linux server.

Prerequisites
^^^^^^^^^^^^^

Ubuntu Server 24.04 LTS (these steps were tested on it) or another currently supported release.

.. code-block:: console

    sudo apt-get update
    sudo apt-get install -y curl ca-certificates gdal-bin git nginx

Install `uv`_ and Node.js (24.15 or newer 24.x, or 26 and newer). ``uv sync`` below downloads the Python version that
SEED needs (``backend/.python-version``). Node 26 and newer do not bundle Corepack, so install pnpm another way (see
:ref:`JavaScript Dependencies <aws-javascript-dependencies>` below).

.. _gdal-version-warning:

.. note:: Django warns (``gis.W001``) when GDAL is older than 3.9, as it is on Ubuntu 24.04 (GDAL 3.8). Older GDAL
   can't block file and network access while it reads a spatial reference, so this install doesn't get Django's
   protection against malicious spatial references. SEED still runs; use a release with GDAL 3.9 or newer to get the
   protection.

SEED needs PostgreSQL with the PostGIS and TimescaleDB extensions, and Redis. Do not install PostgreSQL, PostGIS,
TimescaleDB, or Redis directly on the host for a new SEED deployment. Install Docker and run the repository's Docker
Compose services as described in :ref:`Configure Docker Services <linux-docker-services>` (which also clones the
repository), or use managed services.

Amazon Web Services (AWS) Dependencies
++++++++++++++++++++++++++++++++++++++

The following AWS services can be used for **SEED** but are not required:

* ElastiCache (redis)
* SES

.. note:: Amazon RDS for PostgreSQL cannot host the SEED database. SEED's migrations create the ``timescaledb``
   extension, and RDS does not offer it. Run PostgreSQL with the repository's Docker image (for example, on the EC2
   instance), or use another PostgreSQL service that provides both PostGIS and TimescaleDB.


Python Dependencies
^^^^^^^^^^^^^^^^^^^

Clone the **SEED** repository from **GitHub**, unless you already cloned it to start the Docker services. The clone
checks out the default branch, ``develop``, which includes unreleased changes. For a production server, check out a
release after cloning (``git checkout v<version>`` in ``seed/``) and follow that version's documentation, since the
steps differ between releases.

.. code-block:: console

    $ git clone git@github.com:SEED-platform/seed.git
    $ cd seed

From the repository root, enter the Django project and sync the Python environment with `uv`_:

.. _uv: https://docs.astral.sh/uv/getting-started/installation/

.. code-block:: console

    $ cd backend
    $ export UV_NO_DEV=1
    $ uv sync --frozen

``UV_NO_DEV=1`` keeps ``uv sync`` and ``uv run`` from installing the development dependency group. Add it to your
shell profile and to the environment of the Celery and web server processes: ``uv run`` without it installs the
development group again.


.. _aws-javascript-dependencies:

JavaScript Dependencies
^^^^^^^^^^^^^^^^^^^^^^^

SEED's JavaScript packages are installed with ``pnpm``. Each project pins its pnpm version in its
``package.json``, which Corepack uses. With Node 24, enable Corepack once:

.. code-block:: console

    $ corepack enable

Node 26 and newer do not include Corepack. With those versions, skip ``corepack enable`` and install pnpm another
way, for example ``npm install --global pnpm``; pnpm then switches to the pinned version. If Node is installed
system-wide (for example, in ``/usr/bin``), run ``corepack enable`` or ``npm install --global`` with ``sudo``.

Install the libraries for the legacy AngularJS application from ``backend/``:

.. code-block:: console

    $ pnpm install --prod --frozen-lockfile --ignore-scripts

Then build the new Angular application. The build is written to ``backend/collected_static/ng-app``, which Django
serves at ``/ng-app/``:

.. code-block:: console

    $ cd ../frontend
    $ pnpm install --frozen-lockfile
    $ pnpm build
    $ cd ../backend


Database Configuration
^^^^^^^^^^^^^^^^^^^^^^

Copy the ``local_untracked.py.dist`` file in the ``backend/config/settings`` directory to
``backend/config/settings/local_untracked.py``, and add a ``DATABASES`` configuration with your database username,
password, host, and port. Your database configuration points to a PostgreSQL server that provides the PostGIS and
TimescaleDB extensions, such as the repository's Docker image (see the note above about RDS).

.. code-block:: python

    # Database
    DATABASES = {
        'default': {
            'ENGINE':'django.contrib.gis.db.backends.postgis',
            'NAME': 'seed',
            'USER': '',
            'PASSWORD': '',
            'HOST': '',
            'PORT': '',
        }
    }


.. note::

    In the above database configuration, ``seed`` is the database name, this
    is arbitrary and any valid name can be used as long as the database exists.

The Docker image creates the ``seed`` database for you. On a PostgreSQL server that you provide yourself, create it
with that service's tools, or install the PostgreSQL client and run ``createdb`` against the server:

.. code-block:: console

    $ sudo apt-get install -y postgresql-client
    $ createdb -h <host> -p <port> -U <user> seed

The migrations create the ``timescaledb`` and ``pg_trgm`` extensions, and Django creates ``postgis``, so the database user
that runs the migrations must be allowed to create extensions (or create them beforehand). Some managed services also need
each extension to be allowed in the server's settings first.

create the database tables and migrations:

.. code-block:: console

    $ uv run manage.py migrate


create a superuser to access the system. This command doesn't check the password against SEED's password rules, so
choose a strong one:

.. code-block:: console

    $ uv run manage.py create_default_user --username=admin@example.com --organization=example --password='<password>'

Then set the domain that SEED uses for the links in invitation and password reset emails (a host name, not a URL):

.. code-block:: console

    $ uv run manage.py update_site --domain seed.example.org --name SEED


.. note::

    Every user must be tied to an organization, visit ``/ng-app/profile/admin``
    as the superuser to create parent organizations and add users to them.

Cache and Message Broker
^^^^^^^^^^^^^^^^^^^^^^^^

The SEED project relies on `redis`_ for both cache and message brokering, and
is available as an AWS `ElastiCache`_ service.
Update the ``CELERY_BROKER_URL``, ``CACHES``, and ``CELERY_RESULT_BACKEND`` settings in ``local_untracked.py``.
Edit the lines that the copied ``local_untracked.py.dist`` already has, so that none of them keeps its placeholder
host. Celery needs the result backend for the chords that run imports and other background jobs.

.. _ElastiCache: https://aws.amazon.com/elasticache/

.. _redis: https://redis.io/

.. code-block:: python

    CELERY_BROKER_URL = 'redis://seed-core-cache.ntmprk.0001.usw2.cache.amazonaws.com:6379/1'
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': CELERY_BROKER_URL,
        }
    }
    CELERY_RESULT_BACKEND = CELERY_BROKER_URL

Production Settings
^^^^^^^^^^^^^^^^^^^

Before you start Celery and the web server, set the production settings in ``local_untracked.py`` (``DEBUG``,
``SECRET_KEY``, ``ALLOWED_HOSTS``, and the others), collect the static files, and configure nginx and TLS, as
described in :ref:`Running a production web server <linux-production-web-server>`. Restart Celery and the web server
whenever you change ``local_untracked.py``.

Running Celery the Background Task Worker
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

`Celery`_ is used for background tasks (saving data, matching, data quality checks, etc.)
and must be connected to the message broker queue. From the ``backend`` directory, ``celery``
can be started:

.. code-block:: console

    $ uv run celery -A seed worker -l INFO -c 2 --max-tasks-per-child 1000 -EBS django_celery_beat.schedulers:DatabaseScheduler

.. _Celery: https://docs.celeryq.dev/en/stable/

Running the Web Server
^^^^^^^^^^^^^^^^^^^^^^

Run Hypercorn behind nginx. From the ``backend`` directory, ``bin/start_hypercorn.sh`` starts Hypercorn on
``127.0.0.1:8000``:

.. code-block:: console

    $ bin/start_hypercorn.sh

The mail services (including SES) are described in :doc:`linux`.
