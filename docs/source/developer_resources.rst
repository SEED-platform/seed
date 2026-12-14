Developer Resources
===================

.. toctree::
    migrations
    postgres_upgrade
    translation

General Notes
-------------

The Django project lives in ``backend/`` and the Angular UI in ``frontend/``.
Unless noted otherwise, run the commands in this guide from ``backend/``.

Coding Standards
^^^^^^^^^^^^^^^^

Formatting and lint rules are enforced by tools. Run them before you open a pull request; CI runs the same checks. The
repository's ``.editorconfig`` sets the basics: use spaces, not tabs; indent HTML, JavaScript, and JSON with 2 spaces
and Python with 4; use UTF-8; trim trailing whitespace; and end files with a newline.

* **Python (backend/):** Ruff does the linting and formatting (``backend/ruff.toml``, with a line length of 140) and
  ty does the type checking, both through pre-commit. See the sections below. Follow the style of the surrounding code
  and reuse the existing helpers instead of adding new abstractions. New Python files start with this header:

  .. code-block:: python

      """
      SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
      See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
      """

* **Legacy AngularJS application (backend/seed/static/seed/):** ESLint, Prettier, and Stylelint check this code. Run
  ``pnpm lint`` from ``backend/`` (see :ref:`Testing <developer-resources-testing>`).
* **Angular application (frontend/):** follow the conventions in the `Angular Developer Guide`_, such as standalone
  components, strict typing without ``any``, and Tailwind for styling. Run ``pnpm lint`` from ``frontend/``.

Add tests for the behavior you add or fix, and update the documentation that describes it.

.. _Angular Developer Guide: https://github.com/SEED-platform/seed/blob/develop/frontend/DEVELOPER.md

Pre-commit
^^^^^^^^^^
We use precommit commits for formatting. Set it up locally with

.. code-block:: bash

    uv run pre-commit install

Ruff Settings
^^^^^^^^^^^^^^

Ruff is used to statically verify code syntax. To run ruff locally call:

.. code-block:: bash

    uv run tox -e precommit -- ruff-check
    uv run tox -e precommit -- ruff-format

Python Type Hints
^^^^^^^^^^^^^^^^^

Python type hints are beginning to be added to the SEED codebase. The benefits are
eliminating some accidental typing mistakes to prevent bugs as well as a better IDE
experience.

Usage
*****

SEED does not require exhaustive type annotations, but it is recommended you add them if you
create any new functions or refactor any existing code where it might be beneficial (e.g. types
that appear ambiguous or that the IDE can't determine) and not require a ton of additional effort.

When applicable, we recommend you use `built-in collection types <https://docs.python.org/3/whatsnew/3.9.html#type-hinting-generics-in-standard-collections>`_
such as :code:`list`, :code:`dict` or :code:`tuple` instead of the capitalized types
from the :code:`typing` module. You can also use ``TypedDict`` and ``NotRequired`` from the ``typing_extensions``
package to specify the types of required/optional keys of dictionaries.

Common gotchas:

- If trying to annotate a class method with the class itself, import :code:`from __future__ import annotations`
- If you're getting warnings about runtime errors due to a type name, make sure your IDE is set up to point to the project's uv environment (``backend/.venv``, which uses the Python version in ``backend/.python-version``)
- For justified exceptions, use a rule-specific suppression such as :code:`# ty: ignore[invalid-argument-type]`.

Type Checking
*************

CI currently runs static type checking on the codebase using `ty <https://docs.astral.sh/ty/>`_. For
your own IDE, we recommend the following extensions:

- VSCode: `Pylance <https://marketplace.visualstudio.com/items?itemName=ms-python.vscode-pylance>`_ (uses Microsoft's Pyright type checking)

To run the same type checking applied in CI you can run the following

.. code-block:: bash

    uv run pre-commit run ty --all-files


Django Notes
------------

Adding New Fields to Database
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
Adding new fields to SEED can be complicated since SEED has a mix of typed fields (database fields) and extra data
fields. Follow the steps below to add new fields to the SEED database:

#. Add the field to the PropertyState or the TaxLotState model. Adding fields to the Property or TaxLot models is more complicated and not documented yet.
#. Add field to list in the following locations:

- models/columns.py: Column.DATABASE_COLUMNS
- TaxLotState.coparent or PropertyState.coparent: SQL query and keep_fields

#. Run ``uv run manage.py makemigrations``
#. Add in a Python script in the new migration to add in the new column into every organizations list of columns. Note that the new_db_fields will be the same as the data in the Column.DATABASE_COLUMNS that were added.

    .. code-block:: python

        def forwards(apps, schema_editor):
            Column = apps.get_model("seed", "Column")
            Organization = apps.get_model("orgs", "Organization")

            new_db_fields = [
                {
                    'column_name': 'geocoding_confidence',
                    'table_name': 'PropertyState',
                    'display_name': 'Geocoding Confidence',
                    'column_description': 'Geocoding Confidence',
                    'data_type': 'number',
                }, {
                    'column_name': 'geocoding_confidence',
                    'table_name': 'TaxLotState',
                    'display_name': 'Geocoding Confidence',
                    'column_description': 'Geocoding Confidence',
                    'data_type': 'number',
                }
            ]

            # Go through all the organizations
            for org in Organization.objects.all():
                for new_db_field in new_db_fields:
                    columns = Column.objects.filter(
                        organization_id=org.id,
                        table_name=new_db_field['table_name'],
                        column_name=new_db_field['column_name'],
                        is_extra_data=False,
                    )

                    if not columns.count():
                        new_db_field['organization_id'] = org.id
                        Column.objects.create(**new_db_field)
                    elif columns.count() == 1:
                        # If the column exists, then update the display_name and data_type if empty
                        c = columns.first()
                        if c.display_name is None or c.display_name == '':
                            c.display_name = new_db_field['display_name']
                        if c.data_type is None or c.data_type == '' or c.data_type == 'None':
                            c.data_type = new_db_field['data_type']
                        # If the column exists, then update the column_description if empty
                        if c.column_description is None or c.column_description == '':
                            c.column_description = new_db_field['column_description']
                        c.save()
                    else:
                        print("  More than one column returned")


        class Migration(migrations.Migration):
            dependencies = [
                ('seed', '0090_auto_20180425_1154'),
            ]

            operations = [
                ... existing db migrations ...,
                migrations.RunPython(forwards),
            ]


#. Run migrations ``uv run manage.py migrate``
#. Run unit tests, fix failures. Below is a list of files that need to be fixed (this is not an exhaustive list)

- test_columns.py:test_column_retrieve_schema
- test_columns.py:test_column_retrieve_db_fields

#. (Optional) Update example files to include new fields
#. Test import workflow with mapping to new fields


NGINX Notes
-----------

Toggle *maintenance mode* to display a maintenance page and prevent access to all site resources including API endpoints:

.. code-block:: bash

    docker exec seed_web ./docker/maintenance.sh on
    docker exec seed_web ./docker/maintenance.sh off


AngularJS Integration Notes
---------------------------

Template Tags
^^^^^^^^^^^^^

Angular and Django both use `{{` and `}}` as variable delimiters, and thus the AngularJS variable delimiters are
renamed `{$` and `$}`.

.. code-block:: JavaScript

    window.SEED.apps.seed = angular.module('SEED', ['$interpolateProvider', ($interpolateProvider) => {
      $interpolateProvider.startSymbol('{$');
      $interpolateProvider.endSymbol('$}');
    }]);

Django CSRF Token and AJAX Requests
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

For ease of making angular `$http` requests, we automatically add the CSRF token to all `$http` requests as
recommended by https://django-angular.readthedocs.io/en/latest/integration.html#xmlhttprequest

.. code-block:: JavaScript

    window.SEED.apps.seed.run(($http, $cookies) => {
      $http.defaults.headers.common['X-CSRFToken'] = $cookies['csrftoken'];
    });


Routes and Partials or Views
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Routes in `static/seed/js/seed.js` (the normal angularjs `app.js`)


.. code-block:: JavaScript

  SEED_app.config(['stateHelperProvider', '$urlRouterProvider', '$locationProvider', (stateHelperProvider, $urlRouterProvider, $locationProvider) => {
    stateHelperProvider
      .state({
        name: 'home',
        url: '/',
        templateUrl: static_url + 'seed/partials/home.html'
      })
      .state({
        name: 'profile',
        url: '/profile',
        templateUrl: static_url + 'seed/partials/profile.html',
        controller: 'profile_controller',
        resolve: {
          auth_payload: ['auth_service', '$q', 'user_service', function (auth_service, $q, user_service) {
            var organization_id = user_service.get_organization().id;
            return auth_service.is_authorized(organization_id, ['requires_superuser']);
          }],
          user_profile_payload: ['user_service', function (user_service) {
            return user_service.get_user_profile();
          }]
        }
      });
  }]);

HTML partials in `static/seed/partials/`

Logging
-------

Information about error logging can be found here - https://docs.djangoproject.com/en/stable/topics/logging/

Below is a standard set of error messages from Django.

A logger is configured to have a log level. This log level describes the severity of
the messages that the logger will handle. Python defines the following log levels:

.. code-block:: bash

    DEBUG: Low level system information for debugging purposes
    INFO: General system information
    WARNING: Information describing a minor problem that has occurred.
    ERROR: Information describing a major problem that has occurred.
    CRITICAL: Information describing a critical problem that has occurred.

Each message that is written to the logger is a Log Record. The log record is stored
in the web server & Celery


BEDES Compliance and Managing Columns
-------------------------------------

Columns that do not represent hardcoded fields in the application are represented using
a Django database model defined in the seed.models module. The goal of adding new columns
to the database is to create seed.models.Column records in the database for each column to
import. Currently, the list of Columns is dynamically populated by importing data.

There are default mappings for ESPM are located here:

    https://github.com/SEED-platform/seed/blob/develop/backend/seed/lib/mappings/data/pm-mapping.json


Resetting the Database
----------------------

This is a brief description of how to drop and re-create the database
for the seed application.

The ``psql`` commands below are distributed with the Postgres database,
and are not part of the SEED application. They run in the Docker Compose
database container (``seed_postgres``) as its superuser, ``seed``. If the
PostgreSQL client tools are installed on the host, you can run the same
commands there with ``-h 127.0.0.1 -U seed`` instead. Dropping the
database deletes all of its data, so first confirm that the commands
target the database you mean to reset. PostgreSQL won't drop a database
that has open connections, so stop SEED's web server and Celery first
(for example, ``docker compose stop web web-celery``) and start them
again afterward. The ``migrate`` command will create the
required database tables for SEED and setup initial data that the
application expects (e.g. initial columns for BEDES). The last command
below (spanning multiple lines) will create a new superuser and
organization that you can use to login to the application, and from
there create any other users or organizations that you require.

Below are the commands for resetting the database and creating a new
user:

.. code-block:: bash

    docker exec seed_postgres psql -d postgres -U seed -c 'DROP DATABASE seed;'
    docker exec seed_postgres psql -d postgres -U seed -c 'CREATE DATABASE seed;'
    docker exec seed_postgres psql -d seed -U seed -c 'CREATE EXTENSION IF NOT EXISTS postgis;'
    docker exec seed_postgres psql -d seed -U seed -c 'CREATE EXTENSION IF NOT EXISTS timescaledb;'

    uv run manage.py migrate
    uv run manage.py create_default_user \
        --username=demo@seed-platform.org \
        --password=password \
        --organization=testorg

Restoring a Database Dump
-------------------------

As when resetting the database, stop SEED's web server and Celery first, and start them again afterward.

.. code-block:: bash

    docker exec seed_postgres psql -d postgres -U seed -c 'DROP DATABASE seed;'
    docker exec seed_postgres psql -d postgres -U seed -c 'CREATE DATABASE seed;'
    docker exec seed_postgres psql -d seed -U seed -c 'CREATE EXTENSION IF NOT EXISTS postgis;'
    docker exec seed_postgres psql -d seed -U seed -c 'CREATE EXTENSION IF NOT EXISTS timescaledb;'
    docker exec seed_postgres psql -d seed -U seed -c 'SELECT timescaledb_pre_restore();'

    # restore a previous database dump (must be pg_restore 12+)
    docker exec -i seed_postgres pg_restore -d seed -U seed < /backups/prod-backups/prod_20191203_000002.dump
    # if any errors appear during the pg_restore process check that the `installed_version` of the timescaledb extension where the database was dumped matches the extension version where it's being restored
    # `SELECT default_version, installed_version FROM pg_available_extensions WHERE name = 'timescaledb';`

    docker exec seed_postgres psql -d seed -U seed -c 'SELECT timescaledb_post_restore();'

    uv run manage.py migrate

    # if needed add a user to the database
    uv run manage.py create_default_user \
        --username=demo@seed-platform.org \
        --password=password \
        --organization=testorg

If restoring a production backup to a different deployment update the site settings, which set the domain of the links in invitation, account activation, and password reset emails, and disable celerybeat Salesforce updates/emails. Otherwise, a target that can decrypt the restored Salesforce credentials (see below) keeps syncing properties to the production Salesforce org and emailing sync errors.

Also, when copying a database between environments, preserve the source ``SECRET_KEY`` in the target application's web and Celery containers, or re-encrypt the stored credentials as described in `Changing the Secret Key`_. SEED derives the key that encrypts the third-party credentials stored in the database (the Audit Template password and token, the Salesforce consumer and client secrets, and the BETTER and MapQuest API keys) from it. If the keys differ, the database will restore successfully but those credentials cannot be decrypted.

.. code-block:: bash

    ./manage.py update_site --domain dev1.seed-platform.org --name 'SEED Dev1'

    ./manage.py shell

    from seed.models import Organization
    Organization.objects.filter(salesforce_enabled=True).update(salesforce_enabled=False)

    from django_celery_beat.models import PeriodicTask, PeriodicTasks
    PeriodicTask.objects.filter(enabled=True, name__startswith='salesforce_sync_org-').update(enabled=False)
    PeriodicTasks.update_changed()


.. _changing-the-secret-key:

Changing the Secret Key
-----------------------

The third-party credentials stored in the database are encrypted with a key derived from ``SECRET_KEY`` (not ``SECRET_KEY_FALLBACKS``), so after ``SECRET_KEY`` changes they cannot be decrypted until they are re-encrypted with the new key. Set the new ``SECRET_KEY`` for the web and Celery containers and redeploy them (restarting a container doesn't change its environment). Then turn on maintenance mode (see `NGINX Notes`_), run the ``reencrypt_credentials`` command in the web container, and turn maintenance mode off. Only run the command in maintenance mode while the API is inaccessible: a request that loaded a credential before the command re-encrypted it could otherwise save the old value back. Redeploying the web container turns maintenance mode off so turn it on after redeploying. The command prompts for the old key (or reads it from the ``OLD_SECRET_KEY`` environment variable), re-encrypts every credential that the old key decrypts, and lists the records whose credentials neither key decrypts, which must be re-entered. Add ``--dry-run`` to report what would change without saving it.

Changing ``SECRET_KEY`` also signs everyone out, because it signs sessions and, unless ``JWT_SIGNING_KEY`` is set, the Angular app's logins. API keys keep working. ``JWT_SIGNING_KEY`` can be changed on its own, without re-encrypting anything.

.. code-block:: bash

    docker exec seed_web ./docker/maintenance.sh on
    docker exec -it seed_web ./manage.py reencrypt_credentials --dry-run
    docker exec -it seed_web ./manage.py reencrypt_credentials
    docker exec seed_web ./docker/maintenance.sh off


Migrating the Database
----------------------

Migrations are handles through Django; however, various versions have customs actions for the migrations. See the :doc:`migrations page <migrations>` for more information based on the version of SEED.


.. _developer-resources-testing:

Testing
-------

JS tests can be run with Jasmine at the url `/angular_js_tests/`.

Python unit tests are run with

.. code-block:: bash

    uv run manage.py test --settings=config.settings.test

Note on geocode-related testing:
    Most of these tests use VCR.py and cassettes to capture and reuse recordings of HTTP requests and responses. Given that, unless you want to make changes and/or refresh the cassettes/recordings, there isn't anything needed to run the geocode tests.

    In the case that the geocoding logic/code is changed or you'd like to the verify the MapQuest API is still working as expected, you'll need to run the tests with a small change. Namely, you'll want to provide the tests with an API key via an environment variable called "TESTING_MAPQUEST_API_KEY" or within your local_untracked.py file with that same variable name.

    In order to refresh the actual cassettes, you'll just need to delete or move the old ones which can be found at "seed/tests/data/vcr_cassettes". The API key should be hidden within the cassettes, so these new cassettes can and should be pushed to GitHub.

Note on Salesforce testing:
    The live Salesforce tests skip unless ``SF_DOMAIN``, ``SF_CONSUMER_KEY``, and ``SF_CONSUMER_SECRET`` are set. See :ref:`salesforce-developers`.

Run coverage using

.. code-block:: bash

    uv run coverage run manage.py test --settings=config.settings.test
    uv run coverage report --fail-under=83

JavaScript compliance uses ESLint, SCSS compliance uses StyleLint, and HTML compliance uses Prettier.
Run these in ``backend/`` for the legacy AngularJS UI and in ``frontend/`` for the Angular UI.

.. code-block:: bash

    pnpm lint
    pnpm lint:fix

Building Documentation
----------------------

Older versions of the source code documentation are (still) on readthedocs; however, newer versions are built and pushed to the seed-website repository manually. To build the documentation follow the script below:

.. code-block:: bash

    cd ../docs
    rm -rf htmlout
    uv run --project ../backend sphinx-build -b html source htmlout

For releasing, copy the ``htmlout`` directory into the seed-platform's website repository under ``docs/code_documentation/<new_version>``. Make sure to add the new documentation to the table in the ``docs/developer_resources.md``.

Contribution Instructions / Best Practices
------------------------------------------

You can contribute to SEED in many ways: by using the software, reporting issues, contributing documentation, or contributing code. The GitHub `Contributing to Open Source`_ guide provides a good overview.

If this is the first time contributing and you are outside of the DOE National Lab system, then you will need to review and fill out the contribution agreement which is found in `SEED's Contribution Agreement in the GitHub repository`_. A new feature or other larger contribution also needs a written proposal, and approval of its scope and timeline, before work starts. The agreement describes how.

The desired workflow for development and submitting changes is the following:

#. Fork the repository on GitHub if you do not have access to the repository, otherwise, work within the https://github.com/seed-platform/seed repository.
#. Ensure there is a ticket/issue created for the work you are doing, and verify that the ticket is assigned to you.
#. Create a branch off of develop (unless it is a hotfix, then branch of the appropriate tag). The recommended naming convention is <issue_id>-short-descriptive-name.
#. Make changes and write a test for the code added.
#. Make sure tests pass locally. Most branches created and pushed to GitHub will be tested automatically.
#. Upon completion of the work, create a pull request (PR) against the develop branch (or hotfix branch if applicable). In the PR description fill out the requested information and include the issue number (e.g., #1234).
#. Assign one label to the PR (not the ticket/issue) in order to auto-populate change logs (e.g., Bug, Feature, Maintenance, Performance, Do not publish). This is required and CI will fail if not present.
    * **Bug** (these will appear as "Bug Fixes" in the change log)
    * **Feature** (features will appear as “New Features” item in the change log)
    * **Enhancement** (these will appear as “Improvements" in the change log)
    * **Maintenance** (these will appear under “Maintenance" in the change log)
    * **Performance** (these will appear under “Maintenance" in the change log)
    * **Documentation** (these will appear under “Maintenance" in the change log)
    * **Do not publish** (these will no appear in the change log)
#. Ensure all tests pass.
#. Assign a reviewer to the PR.
#. If the reviewer requests changes, then addresses changes and re-assign the reviewer as needed.
#. Once approved, merge the PR!

Reporting Issues and Getting Help
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

If you find a bug, first make sure it is not an already known issue, then report it in the `issue tracker`_ for this
repository. The bug report and feature request templates ask for the details the team needs. Do not include protected
data such as passwords. The :doc:`help` page lists the resources for SEED users and developers.

Code Review
^^^^^^^^^^^

Before you ask for a review, fill in the pull request template (background, what the PR does, how to test it manually,
the relevant tickets, and screenshots when they help), add the label, and run the checks described under
`Coding Standards`_ and `Testing`_.

The CI workflow (``.github/workflows/ci.yml``) runs on every pull request. It builds the Docker images, runs the
Django tests (split into shards), the legacy AngularJS tests, and the API tests, runs the documentation, pre-commit, and
lint checks, and lints, tests, and builds the Angular application. The pull request needs to pass these checks.

Reviewers look for code that follows the coding standards, is clear, readable, and maintainable, and does what it is
supposed to do. They look for errors, style issues, and missing comments. They expect unit tests with adequate
coverage of the code you submit, and user documentation for new functionality. If the functionality is complex, they
may ask for a written design document. Expect to make changes and to have the code re-reviewed.

To learn the codebase, start with the `backend guide`_, which maps the Django code (API routing, inventory models,
organizations and roles, import, mapping and matching, analyses, and tests) and lists the invariants to preserve, and
the `Angular Developer Guide`_ for the new frontend. The :doc:`data_model`, :doc:`mapping`, and :doc:`matching` pages
describe the core data flow.

.. _Contributing to Open Source: https://opensource.guide/how-to-contribute/
.. _issue tracker: https://github.com/SEED-platform/seed/issues
.. _backend guide: https://github.com/SEED-platform/seed/blob/develop/backend/AGENTS.md

Release Instructions
--------------------

To make a release do the following:

#. Create a branch from develop to prepare the updates (e.g., 2.21.0-release-prep).
#. Update the release version number in ``backend/pyproject.toml`` then run ``uv lock`` in ``backend/`` to update ``backend/uv.lock``. Always use MAJOR.MINOR.RELEASE.
#. Update the ``docs/source/migrations.rst`` file with any required actions.
#. Commit the changes and push the release prep branch to GitHub, then go to the Releases page to draft a new release which will generate the changelog.
#. Copy the GitHub changelog results into ``CHANGELOG.md``. Cleanup the formatting and items as needed (make sure the spelling is correct, starts with a capital letter, if any PRs were missing the ``Do not publish`` label, etc.) and push the changelog update.
#. Make sure that any new UI needing localization has been tagged for translation, and that any new translation keys exist in the lokalise.com project. (see :doc:`translation documentation <translation>`).
#. Create PR for release preparation and merge after tests/reviews pass.
#. Create a new Release using the develop branch and new release number as the tag (https://github.com/SEED-platform/seed/releases). Include list of changes since previous release (e.g., the additions to ``CHANGELOG.md``).
#. Locally, merge the ``develop`` branch into the ``main`` branch and push. :code:`git checkout main; git merge --ff-only origin develop`.
#. Verify that the Docker versions are built and pushed to Docker Hub (https://hub.docker.com/r/seedplatform/seed/tags/).
#. Publish the new documentation in the seed-platform website repository (see instructions above under Building Documentation).

.. _`SEED's Contribution Agreement in the GitHub repository`: https://github.com/SEED-platform/seed/blob/develop/.github/CONTRIBUTING.md
