Salesforce Integration
======================

.. warning::

   **Breaking change:** SEED now connects to Salesforce with the OAuth 2.0 Client Credentials Flow of a Salesforce
   External Client App. Username, password, and security token authentication is no longer supported. Upgrading
   removes the Salesforce credentials saved by earlier versions, and rolling back can't restore them. Synchronization
   stops until an organization owner enters the My Domain URL, consumer key, and consumer secret of an External Client
   App. Set up the app before upgrading (see `Salesforce Administrator Setup`_), and see
   `Upgrading from Username and Password Authentication`_ and the :doc:`migration notes <migrations>`.

SEED's Salesforce integration for individual properties updates Benchmark records in Salesforce with property data
from SEED, and can create the related Accounts and Contacts. This page covers how it authenticates to Salesforce. The
separate Salesforce integration for portfolios of properties has its own settings and is not affected.

How SEED Connects
-----------------

- SEED requests an access token from ``https://<My Domain>/services/oauth2/token`` with
  ``grant_type=client_credentials``, sending the consumer key and consumer secret with HTTP Basic authentication
  (simple-salesforce's native client credentials support).
- Salesforce issues the token for the app's Run As (execution) user, so SEED can access whatever that user can.
  SEED sends API requests to the instance URL from the token response.
- When an access token expires, SEED gets a new one automatically, at most once a minute. There are no refresh tokens,
  no browser login, and no username or password.
- The consumer secret is encrypted in the database with a key derived from ``SECRET_KEY``, like SEED's other stored
  credentials (see :ref:`changing-the-secret-key`). The API never returns it and SEED never displays it.
- SEED only sends a consumer secret to a valid My Domain host (ending in ``.my.salesforce.com``). The saved secret is
  only used with the saved My Domain URL and consumer key, so changing either requires entering the secret again.

Known Limitations
^^^^^^^^^^^^^^^^^

- SEED uses the seed-salesforce client, which creates its own HTTP session, so SEED can't set a timeout on requests to
  Salesforce. A connection that can't be made fails, but a Salesforce host that accepts a connection and never responds
  can stall a sync (or the Celery worker running it) until the connection drops.
- simple-salesforce retries record reads and writes with a new access token without a limit when Salesforce rejects
  the token. SEED limits this to one new token a minute; if Salesforce rejects new tokens as soon as they're issued
  (for example, because sessions are locked to an IP address), syncing reports
  "Salesforce rejected a new access token as soon as it was issued" instead of repeatedly requesting tokens.

.. _salesforce-admin-setup:

Salesforce Administrator Setup
------------------------------

A Salesforce administrator completes these steps, in order, once for each Salesforce org. The menu paths describe recent
Salesforce releases; Salesforce changes Setup labels from time to time, so yours may differ slightly. Salesforce can
take several minutes to apply changes to an app, so if a test fails right after a change, wait and try again.

Prepare an Integration User
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Salesforce runs every SEED request as the app's Run As (execution) user. Use a dedicated, least-privilege integration
user rather than a person's account or an administrator, and grant it only what SEED needs (for example, with a
permission set):

- The user is active and has the **API Enabled** system permission.
- **Benchmark object** (``Benchmark__c``): Read and Edit, with field-level Edit access to every Benchmark field
  configured in SEED (the field mappings and the cycle, status label, all labels, and contact fields) and Read access
  to the unique benchmark ID field, if one is configured.
- **Account** and **Contact**: Read and Create, if SEED is configured to create contacts (the contact or data
  administrator columns).
- **Record types**: if SEED is configured with Account or Contact record types, assign them to the user.
- If the user's profile restricts login IP ranges, allow SEED's outbound IP addresses or relax the IP restrictions in
  the app's OAuth policies.

Create the External Client App
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

#. In Setup, open **External Client App Manager** (search for it in Quick Find) and click
   **New External Client App**.
#. Enter a name (for example, ``SEED``), API name, and contact email. Set the distribution state to **Local**.
#. Under the OAuth settings (**API (Enable OAuth Settings)**), select **Enable OAuth**.
#. Enter a callback URL. The Client Credentials Flow doesn't use it, so an HTTPS URL you control, such as your SEED
   site's URL, works.
#. Add the OAuth scope **Manage user data via APIs (api)**.
#. Under **Flow Enablement**, select **Enable Client Credentials Flow** and accept the warning.
#. Create the app.

Assign the Run As (Execution) User
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

#. Open the app in External Client App Manager, go to its **Policies** tab, and click **Edit**.
#. In the OAuth policies, select **Enable Client Credentials Flow** and enter the integration user's username in
   **Run As (Username)**.
#. If the app only permits admin-approved users, also give the integration user access to the app (for example,
   through its permission set).
#. Save.

Get the Consumer Key and Secret
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

On the app's **Settings** tab, expand **OAuth Settings** and click **Consumer Key and Secret**. Salesforce may ask you
to verify your identity with a code. Copy the consumer key and consumer secret, and share the secret only through a
secure channel, such as a password manager.

Find the My Domain URL
^^^^^^^^^^^^^^^^^^^^^^

In Setup, open **My Domain** and copy the current My Domain URL, which ends in ``.my.salesforce.com``:

- Production: ``https://example.my.salesforce.com``
- Sandbox: ``https://example--sandbox.sandbox.my.salesforce.com``

SEED accepts the full HTTPS URL (a trailing slash is fine) or the bare host shown in Setup
(``example.my.salesforce.com``). It rejects ``http://`` URLs, ports, paths, ``login.salesforce.com``,
``test.salesforce.com``, Lightning Experience URLs (``*.lightning.force.com``), and any other host that doesn't end in
``.my.salesforce.com``. My Domains outside ``salesforce.com``, such as some Government Cloud orgs, aren't supported.

Configure SEED
--------------

An organization owner enters the credentials in SEED:

#. Go to **Organization Settings > Salesforce** (**Organization Settings > Salesforce Integration** in the new
   interface) and enable the Salesforce integration for individual properties, if it isn't already enabled.
#. Enter the **Salesforce My Domain URL**, **Consumer Key**, and **Consumer Secret**.
#. Click **Test Connection**. It tests the values in the form, so you can test before saving.
#. Save the changes.

Afterward, SEED shows whether a consumer secret is saved but never displays it. Leave the **Consumer Secret** field
blank to keep the saved secret. To change the My Domain URL or consumer key, enter the consumer secret again. Clearing
the My Domain URL or consumer key also clears the saved secret.

Rotating the Consumer Secret
----------------------------

#. In Salesforce, generate a new consumer secret for the app (on the app's consumer key and secret page in recent
   releases).
#. In SEED, paste the new secret into **Consumer Secret** and save.
#. Click **Test Connection**.

Once Salesforce applies the new secret, the old one stops working, so update SEED promptly to avoid failed syncs.

Troubleshooting
---------------

Test Connection, manual syncs, and the sync error emails report these messages:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Message
     - Cause and fix
   * - Salesforce credentials are not configured ... Missing: ...
     - The My Domain URL, consumer key, or consumer secret is missing, for example after upgrading from username and
       password authentication. Enter the missing values and save.
   * - Invalid Salesforce My Domain URL ...
     - The URL isn't a My Domain URL, for example a Lightning URL (``*.lightning.force.com``) or
       ``login.salesforce.com``. Copy the URL from Setup > My Domain.
   * - Salesforce did not recognize the consumer key
     - Salesforce returned ``invalid_client_id``. Check the consumer key, and check that the app is in the same org as
       the My Domain URL (for example, production rather than a sandbox). New apps can take several minutes to work.
   * - Salesforce rejected the consumer key or consumer secret
     - Salesforce returned ``invalid_client``. The secret is mistyped or was rotated. Enter the current secret again.
   * - Salesforce refused the client credentials ... Run As (execution) user ...
     - Salesforce returned ``invalid_grant`` (for example, "no client credentials user enabled"). Enable the Client
       Credentials Flow in the app's policies and assign an active Run As user with the API Enabled permission.
   * - Salesforce did not accept the client credentials grant
     - Salesforce returned ``unsupported_grant_type``. Enable the Client Credentials Flow in the app's OAuth settings,
       and check the My Domain URL.
   * - Salesforce is unavailable (HTTP 503), Salesforce ... did not respond, or Could not connect to Salesforce ...
     - Usually temporary. Check the My Domain URL and try again later.
   * - Enter the consumer secret again to change the Salesforce My Domain URL or consumer key.
     - The saved secret is only used with the saved My Domain URL and consumer key. Enter the secret along with the
       change (Test Connection reports a similar message).
   * - Test Connection succeeds, but syncs fail with access or field errors
     - The Run As user lacks object, field, or record type permissions. See `Prepare an Integration User`_.

Upgrading from Username and Password Authentication
---------------------------------------------------

The ``seed`` migration ``0261_salesforce_oauth_client_credentials``:

- Clears and drops the legacy credential columns: ``url`` (the instance URL), ``username``, ``password``,
  ``security_token``, and ``domain``.
- Keeps every Salesforce configuration and its labels, columns, field names, mappings, sync schedule (the
  ``salesforce_sync_org-<id>`` Celery beat periodic task), logging email, and last update date.
- Adds ``my_domain_url``, ``consumer_key``, and ``consumer_secret``, which start empty.

Until an organization enters its credentials, the scheduled sync skips it without authenticating or emailing errors,
and manual syncs and Test Connection report that the credentials are not configured. After valid credentials are
saved, syncing resumes from the saved last update date.

Reversing the migration or rolling back the application only restores empty columns: the removed credentials can't be
restored. The dropped data may remain in PostgreSQL storage until it's vacuumed, and in existing backups. Before
migration ``0260_encrypt_credentials`` (which runs in the same upgrade when upgrading from a release), the password was
only signed, not encrypted, and the security token was stored in plain text, so backups from before the upgrade
contain them in readable form. Reset the old integration user's password and security token after upgrading.

.. _salesforce-developers:

Developers and CI
-----------------

Settings
^^^^^^^^

The live Salesforce tests authenticate to a test sandbox's External Client App. ``config/settings/test.py``,
``docker_test.py``, and ``docker_dev.py`` read these settings from environment variables unless
``local_untracked.py`` sets them:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Setting
     - Value
   * - ``SF_DOMAIN``
     - The full My Domain URL, for example ``https://example--sandbox.sandbox.my.salesforce.com``. A bare host also
       works; simple-salesforce's ``example.my`` form, ``login``, and ``test`` aren't accepted.
   * - ``SF_CONSUMER_KEY``
     - The app's consumer key.
   * - ``SF_CONSUMER_SECRET``
     - The app's consumer secret.

They replace ``SF_INSTANCE``, ``SF_USERNAME``, ``SF_PASSWORD``, ``SF_SECURITY_TOKEN``, and the old ``SF_DOMAIN``
(``test`` for sandboxes), which should be removed from your environment and ``local_untracked.py``. The live tests
skip when any of the three settings is empty. When all three are set, invalid credentials fail the tests instead of
skipping them.

Running the Live Tests
^^^^^^^^^^^^^^^^^^^^^^

.. code-block:: bash

    export SF_DOMAIN=https://example--sandbox.sandbox.my.salesforce.com
    export SF_CONSUMER_KEY='<consumer key>'
    export SF_CONSUMER_SECRET='<consumer secret>'

    cd backend
    # Standalone connectivity test, which needs no database (the salesforce-connection CI job)
    uv run pytest seed/tests/test_salesforce_connection.py -v
    # Live API tests, which need the test database
    uv run python manage.py test seed.tests.test_salesforce_views --settings=config.settings.test

    # In Docker, pass the variables into the container
    docker exec --env SF_DOMAIN --env SF_CONSUMER_KEY --env SF_CONSUMER_SECRET seed_web /bin/bash -lc \
        'uv run python manage.py test seed.tests.test_salesforce_views --settings=config.settings.docker_test'

Alternatively, set ``SF_DOMAIN``, ``SF_CONSUMER_KEY``, and ``SF_CONSUMER_SECRET`` in ``local_untracked.py``. Never
commit these values.

GitHub Actions
^^^^^^^^^^^^^^

The ``salesforce-connection`` CI job runs the standalone connectivity test, and the Django test jobs pass the three
values into the container with ``docker exec --env``. Forks and Dependabot pull requests don't receive secrets, so the
live tests skip there.

Maintainers must update the repository's Actions secrets and variables manually, right after this change is merged.
Until then, the new live tests skip because ``SF_CONSUMER_KEY`` and ``SF_CONSUMER_SECRET`` aren't set. Adding those two
secrets early is harmless, but changing ``SF_DOMAIN`` while the old secrets exist makes the live tests of code from
before this change fail, so change ``SF_DOMAIN`` and delete the old secrets together:

#. Add the repository secrets ``SF_CONSUMER_KEY`` and ``SF_CONSUMER_SECRET`` with the test sandbox's External Client
   App credentials.
#. Change the repository variable ``SF_DOMAIN`` (``vars.SF_DOMAIN``, formerly ``test``) to the sandbox's full My
   Domain URL. While ``SF_DOMAIN`` is still ``test``, the live tests fail once the new secrets are set.
#. Make the same changes in the ``copilot`` environment (Settings > Environments > copilot): the secrets
   ``SF_CONSUMER_KEY`` and ``SF_CONSUMER_SECRET`` and the variable ``SF_DOMAIN``.
#. Delete the old ``SF_INSTANCE``, ``SF_USERNAME``, ``SF_PASSWORD``, and ``SF_SECURITY_TOKEN`` secrets from the
   repository and the ``copilot`` environment.

API Changes
^^^^^^^^^^^

``/api/v3/salesforce_configs/`` no longer accepts or returns ``url``, ``username``, ``password``, ``security_token``,
or ``domain``. It adds:

- ``my_domain_url``: returned in canonical form (``https://<host>``).
- ``consumer_key``: returned in plain text.
- ``consumer_secret``: write-only. A blank, null, or omitted value keeps the saved secret, so never send a placeholder.
- ``consumer_secret_configured``: read-only, whether a usable secret is saved.

``POST /api/v3/salesforce_configs/salesforce_connection/`` tests ``my_domain_url``, ``consumer_key``, and
``consumer_secret`` in its ``salesforce_config`` body. A blank ``consumer_secret`` tests the saved secret, but only with
the saved My Domain URL and consumer key.
