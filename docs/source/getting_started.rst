Getting Started
===============

The repository holds both projects: the Django project, including the legacy AngularJS UI, is in ``backend/`` and the
Angular UI is in ``frontend/``. Each project has its own lockfile and test commands, which the guides below list.

Development Setup
-----------------

* :doc:`setup_osx`: macOS and Windows (Docker Desktop with WSL 2). Django runs on your machine and Docker provides
  PostgreSQL and Redis.
* :doc:`setup_docker`: everything runs in containers, with live reloading of the Python code and debugging. Rebuild
  the image after changing the Angular code.
* :doc:`linux`: general Linux setup.
* The new Angular UI has a hot-reloading development server; see the `Angular README`_.

When your environment works, see :doc:`developer_resources` for the coding standards, the tests, and the process for
contributing a change.

.. _Angular README: https://github.com/SEED-platform/seed/blob/develop/frontend/README.md

.. toctree::
    :maxdepth: 2

    setup_osx
    setup_docker
