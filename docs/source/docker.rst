========================
Docker Deployment on AWS
========================

Amazon Web Services (`AWS`_) provides the preferred hosting for the SEED Platform.

**seed** is a `Django Project`_ and Django's documentation is an excellent place for general
understanding of this project's layout.

.. _Django Project: https://www.djangoproject.com/

.. _AWS: https://aws.amazon.com/

Installation
^^^^^^^^^^^^

Ubuntu Server (a currently supported LTS release) on an m7i.2xlarge for a production instance

* After launching the instance, install Docker Engine and the Docker Compose plugin with
  `Docker's Ubuntu instructions <https://docs.docker.com/engine/install/ubuntu/>`_, then add your user to the
  ``docker`` group.

.. code-block:: console

    # Add your user to the docker group
    sudo groupadd docker
    sudo usermod -aG docker $USER
    newgrp docker

.. note:: It is okay if the first command fails

* Verify that the DNS is working correctly. Run the following and verify the response lists IPs (v6 most likely)

.. code-block:: console

    # verify that the dns resolves
    docker run --rm seedplatform/seed getent hosts seed-platform.org
    # or
    docker run --rm tutum/dnsutils nslookup email.us-west-2.amazonaws.com

* Checkout SEED (or install from the releases). The clone checks out the default branch, ``develop``, which includes
  unreleased changes. For a production instance, check out a release after cloning (``git checkout v<version>`` in
  ``seed/``) and follow that version's documentation, since the steps differ between releases.

.. code-block:: console

    git clone git@github.com:SEED-platform/seed.git
    cd seed

* Add the server settings that ``docker-compose.yml`` passes through to the containers into profile.d. For example
  add the content below (appropriately filled out) into /etc/profile.d/seed.sh

.. code-block:: console

    # For SES
    export AWS_ACCESS_KEY_ID=<AWS_ACCESS_KEY>
    export AWS_SECRET_ACCESS_KEY=<AWS_SECRET_KEY>
    export AWS_SES_REGION_NAME=us-west-2
    export AWS_SES_REGION_ENDPOINT=email.us-west-2.amazonaws.com
    export SERVER_EMAIL=user@seed-platform.org

    # For custom cookie validity duration
    export COOKIE_EXPIRATION=1209600


* Before launching the first time, make sure the persistent volumes exist.

.. code-block:: console

    docker volume create --name=seed_pgdata
    docker volume create --name=seed_media

* Set your own secrets in a ``docker-compose.override.yml`` next to ``docker-compose.yml``, which Docker Compose loads
  automatically and git ignores:

  * ``SECRET_KEY``, for the web and Celery containers: they refuse to start without one, or with a published example.
    Generate one with ``python3 -c "import secrets; print(secrets.token_urlsafe(50))"``.
  * ``POSTGRES_PASSWORD``, the same in all three services, replacing the example in ``docker-compose.yml``. Postgres is
    only published on the host's loopback address.
  * ``ALLOWED_HOSTS``: the comma-separated host names that SEED serves, plus ``localhost`` for the health check.
    Without it, SEED accepts any ``Host`` header and logs a warning.
  * ``SEED_ADMIN_USER`` and ``SEED_ADMIN_PASSWORD``, to create a SEED admin user on the first start. The user is only
    created when both are set and the account doesn't exist yet.
  * ``JWT_SIGNING_KEY`` (optional): signs logins with a key of their own instead of ``SECRET_KEY``, so it can be
    rotated without re-encrypting the stored credentials.

.. code-block:: yaml

    services:
      db-postgres:
        environment:
          - POSTGRES_PASSWORD=<database password>
      web:
        environment:
          - POSTGRES_PASSWORD=<database password>
          - SECRET_KEY=<secret key>
          - ALLOWED_HOSTS=seed.example.org,localhost
          - SEED_ADMIN_USER=<admin email>
          - SEED_ADMIN_PASSWORD=<admin password>
          - SEED_ADMIN_ORG=<organization>
      web-celery:
        environment:
          - POSTGRES_PASSWORD=<database password>
          - SECRET_KEY=<secret key>
          - ALLOWED_HOSTS=seed.example.org,localhost

* **Upgrading from the example key:** earlier ``docker-compose.yml`` files set a published ``SECRET_KEY``, which lets
  anyone sign in as any user. Treat a deployment that ran with it as compromised: set a new key as above, re-encrypt
  the stored credentials as described in `Changing the Secret Key`_ (the old key is the one in your previous
  ``docker-compose.yml``), and review the superusers and API keys.

* **Redis:** SEED's cache and its Celery broker share one Redis database, and the cache stores values with pickle, so
  anyone who can write to Redis can run code in SEED's web and Celery processes. Keep Redis on a private network.
  ``docker-compose.yml`` doesn't publish Redis, so a password matters most for a shared or external Redis
  (``REDIS_HOST``), which should also use TLS. To set one, add the same password to db-redis and to the web and Celery
  containers, and restart all three together. Set ``REDIS_PASSWORD`` to the password as is: SEED URL-encodes it, so
  remove any percent-encoding added for earlier versions.

.. code-block:: yaml

    services:
      db-redis:
        command: ["redis-server", "--requirepass", "<redis password>"]
      web:
        environment:
          - REDIS_PASSWORD=<redis password>
      web-celery:
        environment:
          - REDIS_PASSWORD=<redis password>

.. _`Changing the Secret Key`: developer_resources.html#changing-the-secret-key

* Build the image from your checkout and launch the project. Without the build, Docker Compose runs the published
  release image (``seedplatform/seed:latest``) instead of your checkout.

.. code-block:: console

    cd <checkout dir>
    docker compose build
    docker compose up -d


.. _`JSON Type`: https://www.postgresql.org/docs/9.4/datatype-json.html
