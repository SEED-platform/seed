Installation using Docker
=========================

Docker works natively on Linux, macOS, and Windows through Docker Engine or
Docker Desktop. These instructions assume Docker Compose v2, which is invoked
as ``docker compose``.

Docker Compose starts the required PostgreSQL/PostGIS/TimescaleDB and Redis
containers. Developers do not need to install PostgreSQL, PostGIS, TimescaleDB,
or Redis on the host machine.

Run the Docker commands below from the repository root, which is the build
context for both images. The Dockerfiles install Python with ``uv`` and use
Node 24 with pnpm through Corepack. Both images build the Angular UI in
``frontend/`` into the assets that Django serves from ``/ng-app/``.

Docker Native (Ubuntu)
----------------------

Follow instructions `here <https://docs.docker.com/engine/install/ubuntu/>`_.

* `Install Docker Compose <https://docs.docker.com/compose/install/>`_ if your
  Docker installation does not already include Compose v2.


Docker Native (Windows/macOS)
-----------------------------

Follow instructions `for Mac <https://docs.docker.com/desktop/setup/install/mac-install/>`_
or `for Windows <https://docs.docker.com/desktop/setup/install/windows-install/>`_.
Docker Desktop includes Compose v2.

On Windows, use Docker Desktop with the WSL 2 backend. Run repository commands
from a WSL 2 shell when you need Linux-compatible paths or shell behavior.


Building and Running Containers for Non-Development
-------------------------------------------------------

The Docker Compose database service uses ``timescale/timescaledb-ha:pg18.3-ts2.26.4-oss``.
The Redis service uses ``redis:8-alpine``.
The image's default ``PGDATA`` directory is ``/home/postgres/pgdata/data``; compose mounts the
``seed_pgdata`` volume at ``/home/postgres/pgdata`` so the container can manage its ``data``
subdirectory.
Existing volumes from older major Postgres versions cannot be started directly
with this image. If you need to keep data from an older Postgres volume, follow
the dump/restore process in :doc:`postgres_upgrade` before starting Postgres 18.
If you do not need the old data, recreate the database volume instead.

* Run Docker Compose

    .. code-block:: bash

        docker compose build

    `Be Patient`_ ... If the containers build successfully, create a ``docker-compose.override.yml`` with your own
    ``SECRET_KEY`` and database password, and optionally ``SEED_ADMIN_USER`` and ``SEED_ADMIN_PASSWORD`` for an admin
    user, as described in :doc:`docker`. The web and Celery containers refuse to start without a ``SECRET_KEY`` of
    your own. Then start the containers:

    .. code-block:: bash

        docker volume create --name=seed_pgdata
        docker volume create --name=seed_media
        docker compose up

    **Note that you may need to build the containers a couple times for everything to converge**

* Log in with the ``SEED_ADMIN_USER`` and ``SEED_ADMIN_PASSWORD`` you set. Without them, no admin user is created;
  create one with ``docker exec -it seed_web ./manage.py create_default_user --username=<email> --password=<password>``.

Using Docker for Development
----------------------------

The development environment is configured for live reloading and debugging. It
builds from ``Dockerfile-dev`` and layers ``docker-compose.dev.yml`` on top of
the base ``docker-compose.yml``.

Build
^^^^^

.. code-block:: bash

    # create volumes for the database and media directory
    docker volume create --name=seed_pgdata
    docker volume create --name=seed_media

    # build the images
    docker compose -f docker-compose.yml -f docker-compose.dev.yml build

Running the Server
^^^^^^^^^^^^^^^^^^

NOTE: the server config is sourced from config.settings.docker_dev, which will include
your backend/config/settings/local_untracked.py if it exists. If you have a local_untracked.py,
make sure it doesn't overwrite the database or celery configuration!

.. code-block:: bash

    docker compose -f docker-compose.yml -f docker-compose.dev.yml up

``http://localhost/`` opens the Angular application at ``http://localhost/ng-app/``.
The legacy AngularJS application is available at ``http://localhost/app/``. The image build
compiles ``frontend/`` into the image, and the dev Compose file mounts only
``backend/seed`` and ``backend/config``, so rebuild the image after changing the
Angular code.

The health check is available at ``http://localhost/api/health_check/``. A
healthy container stack returns ``200 OK`` with ``postgres``, ``redis``, and
``celery`` all set to ``success``. If the endpoint returns ``418 I'm a Teapot``,
one of the required services is not connected; the JSON response identifies the
failing service.

If the server doesn't start successfully, and :code:`docker compose logs` doesn't help,
the Hypercorn dev server probably failed to start due to an error in your config or code.
Unfortunately docker application logging doesn't appear to work when the container is first started.
Just try running the server yourself with docker exec, and see what the output is.

The development Docker Compose file has some configurable parameters for specifying volumes to use:

- SEED_DB_VOLUME: the name of the docker volume to mount for postgres
- SEED_MEDIA_VOLUME: the name of the docker volume to mount for the seed media folder

Docker will use environment variables from the shell or from a .env file to set these values.

This is useful if you want to switch between different databases for testing.
For example, if you want to create a separate volume for storing a production backup, you could do the following

.. code-block:: bash

    docker volume create --name=seed_pgdata_prod
    SEED_DB_VOLUME=seed_pgdata_prod docker compose -f docker-compose.yml -f docker-compose.dev.yml up

NOTE: you'll need to run :code:`docker compose down` to remove the containers before you
can restart the containers connecting to different volumes.

Running Tests
^^^^^^^^^^^^^

While the containers are running (i.e., after running the docker compose up command), use docker exec to run tests in the web container:

.. code-block:: bash

    docker exec -it seed_web uv run manage.py test --settings config.settings.docker_test

Django's test runner doesn't capture :code:`stdout` unless you add :code:`--buffer`, so :code:`print` output appears while the tests run.

Also worth noting: SEED's debug and info log messages (:code:`_log.debug`, :code:`_log.info`, etc.) don't display, whether or not a test fails, because the :code:`LOGGING` setting (from :code:`config/settings/docker_dev.py`, or from your :code:`local_untracked.py` if it sets one) has no handler that prints them. Set :code:`LOGGING` in your :code:`local_untracked.py` to see them.

Debugging
^^^^^^^^^

To use pdb on the server, the web container has `remote-pdb <https://github.com/ionelmc/python-remote-pdb>`_ installed.
In your code, insert the following

.. code-block:: bash

    import remote_pdb; remote_pdb.set_trace()

Once the breakpoint is triggered, you should see the web container log something like "RemotePdb session open at 127.0.0.1:41653, waiting for connection ...".
To connect to the remote session, run netcat from inside the container (using the appropriate port).

.. code-block:: bash

    docker exec -it seed_web nc 127.0.0.1 41653

Debugging with VS Code
^^^^^^^^^^^^^^^^^^^^^^

The dev image includes `debugpy <https://github.com/microsoft/debugpy>`_ and the web container publishes
port 5678 on localhost, so you can set breakpoints in VS Code and attach to a process running in the container.
Rebuild the image and recreate the containers after pulling these changes.

Add the following configuration to the repository root's ``.vscode/launch.json`` (``.vscode`` is git-ignored, so this is a local file):

.. code-block:: json

    {
        "name": "Docker: Attach to seed_web (debugpy)",
        "type": "debugpy",
        "request": "attach",
        "connect": {"host": "localhost", "port": 5678},
        "pathMappings": [
            {"localRoot": "${workspaceFolder}/backend/seed", "remoteRoot": "/seed/seed"},
            {"localRoot": "${workspaceFolder}/backend/config", "remoteRoot": "/seed/config"}
        ],
        "django": true,
        "justMyCode": false
    }

Then:

1. Set a breakpoint in a file under ``backend/seed/``.
2. Start a process in the container that waits for the debugger, for example a test module:

   .. code-block:: bash

       docker exec -it seed_web python -Xfrozen_modules=off -m debugpy --listen 0.0.0.0:5678 --wait-for-client manage.py test --settings config.settings.docker_test seed.tests.test_benchmark_data_views

3. In VS Code, run the "Docker: Attach to seed_web (debugpy)" configuration. Execution stops at your breakpoint.

The command blocks until VS Code attaches, and you must attach again every time you start a new process. This approach
is intended for tests and one-off commands such as ``manage.py shell``; it is not reliable for the hypercorn server
because of ``--reload``.

.. _Be Patient: https://www.youtube.com/watch?v=f4hkPn0Un_Q
