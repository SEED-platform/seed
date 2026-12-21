API
===

Authentication
--------------
Authentication is handled via an encoded authorization token set in a HTTP header.
To request an API token, go to ``/ng-app/profile/developer`` and click 'Get a New API Key'.

Authenticate every API request with your username (email, all lowercase) and the API key via `Basic Auth`_.
The header is sent in the form of ``Authorization: Basic <credentials>``, where credentials is the base64 encoding of the email and key joined by a single colon ``:``.

.. _Basic Auth: https://en.wikipedia.org/wiki/Basic_access_authentication

Using Python, use the requests library::

    import requests

    result = requests.get('https://seed-platform.org/api/version/', auth=(user_email, api_key))
    print(result.json())

Using curl, pass the username and API key as follows::

  curl -u user_email:api_key https://seed-platform.org/api/version/

If the credentials are invalid, the response's status code will be 401, with a JSON error message. Requests without credentials get a 403 response.

Payloads
--------

Many requests require a JSON-encoded payload and parameters in the query string of the url. A frequent
requirement is including the organization_id of the org you belong to. For example::

  curl -u user_email:api_key "https://seed-platform.org/api/v3/cycles/?organization_id=12"

Or with a JSON payload::

  curl -u user_email:api_key -X PUT \
    -H "Content-Type: application/json" \
    -d '{"role": "viewer"}' \
    "https://seed-platform.org/api/v3/users/12/role/?organization_id=6"

Using Python::

  import requests

  result = requests.put('https://seed-platform.org/api/v3/users/12/role/',
                        params={'organization_id': 6},
                        json={'role': 'viewer'},
                        auth=(user_email, api_key))
  print(result.json())

Responses
---------

Responses from all requests will be JSON-encoded objects, as specified in each endpoint's documentation.
In the case of an error, most endpoints will return this instead of the expected payload (or an HTTP status code)::

    {
        "status": "error",
        "message": "explanation of the error here"
    }

API Endpoints
-------------

A list of interactive endpoints are available by accessing the API menu item on the left navigation
pane within your account on your SEED instance.

Every running SEED server also serves swagger documentation at ``/api/swagger/``. Sign in with its Login link first, since
signing in to the Angular UI doesn't sign you in there: signed out, it leaves out most endpoints, though it still lists
many that need an account. Signed in, it lists every endpoint, including ones your organizations and roles don't let you
call. To get the full schema without an account, run
``uv run python manage.py spectacular --file schema.yml`` from ``backend/`` in a SEED development environment.
The OpenAPI 3 schema itself is available at ``/api/schema/`` (YAML by default, or JSON with ``?format=json``).

Python Client
-------------

`py-seed`_ is a Python client for the SEED API.

.. _py-seed: https://github.com/SEED-platform/py-seed
