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

Install `uv`_, which also installs the Python version that SEED needs (``backend/.python-version``), and Node.js
(24.15 or newer 24.x, or 26 and newer). Node 26 and newer do not bundle Corepack, so install pnpm another way (see
:ref:`JavaScript Dependencies <aws-javascript-dependencies>` below).

.. note:: Django warns (``gis.W001``) when GDAL is older than 3.9, as it is on Ubuntu 24.04 (GDAL 3.8). The warning
   does not stop SEED from running; use a release with a newer GDAL to remove it.

SEED needs PostgreSQL with the PostGIS and TimescaleDB extensions, and Redis. Do not install PostgreSQL, PostGIS,
TimescaleDB, or Redis directly on the host for a new SEED deployment. Run the repository's Docker Compose services
(see :doc:`linux`), or use managed services.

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

Clone the **SEED** repository from **github**

.. code-block:: console

    $ git clone git@github.com:SEED-platform/seed.git

enter the Django project and sync the Python environment with `uv`_

.. _uv: https://docs.astral.sh/uv/getting-started/installation/

.. code-block:: console

    $ cd seed/backend
    $ uv sync --frozen --no-dev


.. _aws-javascript-dependencies:

JavaScript Dependencies
^^^^^^^^^^^^^^^^^^^^^^^

SEED's JavaScript packages are installed with ``pnpm``. Each project pins its pnpm version in its
``package.json``, which Corepack uses. Run ``corepack enable`` once (Node 24 includes Corepack; with Node 26 or newer,
install pnpm another way, for example ``npm install --global pnpm``, and it switches to the pinned version).

Install the libraries for the legacy AngularJS application from ``backend/``:

.. code-block:: console

    $ corepack enable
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
    The Docker image creates its ``seed`` database for you.

If the database does not exist yet, create it within the postgres ``psql`` shell:

.. code-block:: psql

    CREATE DATABASE seed;

or from the command line:

.. code-block:: console

    createdb seed

The migrations create the ``timescaledb`` extension, and Django creates ``postgis``, so the database user that runs
the migrations must be allowed to create extensions (or create them beforehand).

create the database tables and migrations:

.. code-block:: console

    $ export UV_NO_DEV=1
    $ uv run manage.py migrate


create a superuser to access the system

.. code-block:: console

    $ uv run manage.py create_default_user --username=demo@example.com --organization=example --password=demo123


.. note::

    Every user must be tied to an organization, visit ``/app/#/profile/admin``
    as the superuser to create parent organizations and add users to them.

Cache and Message Broker
^^^^^^^^^^^^^^^^^^^^^^^^

The SEED project relies on `redis`_ for both cache and message brokering, and
is available as an AWS `ElastiCache`_ service.
``local_untracked.py`` should be updated with the ``CACHES`` and ``CELERY_BROKER_URL``
settings.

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

The production settings (``DEBUG``, ``SECRET_KEY``, and static files), the nginx configuration, and the mail
services (including SES) are described in :doc:`linux`.
