SEED Agent
==========

The SEED Agent answers questions in plain language with a language model. It has two parts in the
new Angular UI:

* **Query Agent** on a property's detail page (left navigation) answers questions about that
  property from its record, the documents uploaded for it (PDF, Word, OSM, and IDF files, such as
  feasibility reports, which are marked as such when uploaded) and its
  BuildingSync or HPXML files, citing the document and page it relied on.
* **Ask the agent** on the properties inventory page answers questions about the buildings in a
  cycle, such as "which buildings have an EUI over 100?" or "which buildings have large summer
  energy use?". It replies with a short summary and applies the matching filter to the inventory
  grid.

The agent is off by default. It runs in the SEED web process (no extra service) and reaches the
model through an OpenAI-compatible API, so it works with LM Studio, Ollama, vLLM, and hosted
endpoints.

Run it locally with LM Studio
-----------------------------

1. Install `LM Studio <https://lmstudio.ai>`_ and open it once (then run
   ``~/.lmstudio/bin/lms bootstrap`` so the ``lms`` command exists). From the repository root:

   .. code-block:: bash

       make llm-models   # download the chat model and nomic-embed-text-v1.5 (once)
       make llm          # start the LM Studio server on 127.0.0.1 and load both models
       make dev-agent    # like `make dev`, with the agent enabled against those models

   ``make llm`` is safe to repeat: it only loads what is not loaded yet, with a context length of
   16384 tokens (LM Studio's default is smaller and silently cuts off the excerpts). Use
   ``make llm-status`` to see what is loaded and ``make llm-stop`` to unload the chat model.
   Set ``AGENT_LLM_MODEL`` and ``AGENT_LLM_KEY`` on the command line to use another chat model.
2. Or do it by hand: download a chat model and the embedding model in LM Studio, load them,
   start its server (Developer tab; ``127.0.0.1:1234``), then enable the agent and start SEED and
   a Celery worker (or use eager Celery, as described in the README):

   .. code-block:: bash

       export SEED_AGENT_ENABLED=true
       cd backend && uv run python manage.py migrate
       uv run python manage.py runserver

3. Open a property in the new UI (``/ng-app/``), upload a PDF on its detail page, and open
   **Query Agent**. Documents, and BuildingSync or HPXML files once imported onto the property, are
   read in the background. The page lists each
   document's status and has a button to read them again, for example after changing the
   embedding model.

Choosing a model
~~~~~~~~~~~~~~~~

The live tests (see Testing) were run against these models on an Apple M3 Pro with 36 GB of
memory. Speeds are tokens per second while generating; they were measured while other models
shared the GPU, so expect better on a quiet machine.

.. list-table::
   :header-rows: 1
   :widths: 30 12 12 46

   * - Model (LM Studio key)
     - Memory
     - Speed
     - Live tests
   * - ``granite-4.2-8b-mlx`` (IBM, default)
     - 5 GB
     - ~25
     - 27 of 27 (the whole suite). A reasoning model whose thinking cannot be turned off in LM
       Studio, and thinking uses the token budget, so a filter plan could run out of tokens before
       it answered. SEED ends each question with the ``{reasoning effort: low}`` marker the model's
       chat template reads (a plan then takes a few seconds, not up to two minutes), and asks again
       with four times the budget when a reply is empty because thinking used it all.
   * - ``gemma-4-12b-it-mlx``
     - 7 GB
     - ~15
     - 22 of 22 (when the suite had 22 tests). The previous default: larger and slower, and it does
       not think first.
   * - ``google/gemma-4-e4b``
     - 7 GB
     - ~25
     - 19 of the first 20 (not run on the advisor tests); it reads "summer" energy as annual. A
       reasoning model: set ``SEED_AGENT_REASONING_EFFORT=none`` or it spends its token budget
       thinking and returns nothing.
   * - ``granite-4.0-h-tiny-mlx`` (IBM)
     - 4 GB
     - ~78
     - 20 of 22, in about half the time. On a follow-up question it drops the earlier filter, and it
       invents an installer when the documents do not say. The advisor tests pass.
   * - ``granite-4.0-h-small-mlx`` (IBM)
     - 18 GB
     - ~17
     - Not recommended. No faster than the 12B model; its advisor summary repeats one measure and
       cites sources that do not exist, and with a looser prompt its detailed report invented costs
       and savings. LM Studio refuses to load it beside other large models.
   * - ``llama-3.2-3b-instruct`` (Meta)
     - 2 GB
     - ~57
     - 14 of 22; too small to rely on.

The smaller models are faster but make mistakes the default does not, so prefer the default.
Other models have not been evaluated; run the live tests (see Testing) against one before relying
on it. An 8B model can still slip, for example by writing a component's "condition index" of 90 out of
100 as "90%" or by adding a rule of thumb that no source states; the advisor's instructions forbid
both, and the live tests check for invented figures.

Settings
--------

All settings are environment variables read in ``config/settings/common.py``.

.. list-table::
   :header-rows: 1
   :widths: 34 26 40

   * - Variable
     - Default
     - Meaning
   * - ``SEED_AGENT_ENABLED``
     - ``false``
     - Turns the agent on. Endpoints return 404 when off.
   * - ``SEED_AGENT_LLM_URL``
     - ``http://127.0.0.1:1234/v1``
     - Base URL of the OpenAI-compatible server.
   * - ``SEED_AGENT_CHAT_MODEL``
     - (empty)
     - Chat model id; empty uses the first non-embedding model the server lists.
   * - ``SEED_AGENT_EMBED_MODEL``
     - ``text-embedding-nomic-embed-text-v1.5``
     - Embedding model id; empty means keyword search only.
   * - ``SEED_AGENT_API_KEY``
     - (empty)
     - Bearer token for servers that need one.
   * - ``SEED_AGENT_ALLOWED_HOSTS``
     - (empty)
     - Comma-separated non-local hosts that may receive SEED data (https only).
   * - ``SEED_AGENT_TIMEOUT_SECONDS``
     - ``300``
     - Timeout of a request to the model server.
   * - ``SEED_AGENT_THROTTLE_RATE``
     - ``20/minute``
     - Questions per user (property, inventory and advice together). Empty for no limit.
   * - ``SEED_AGENT_MAX_STREAMS_PER_ORG``
     - ``3``
     - Answers an organization can stream at once; more get HTTP 429. ``0`` for no limit.
   * - ``SEED_AGENT_REASONING_EFFORT``
     - (empty)
     - Sent as ``reasoning_effort`` with chat requests when set. Use ``none`` with reasoning
       models such as ``gemma-4-e4b``, which otherwise spend the whole token budget thinking and
       return an empty answer. Leave empty for servers that reject the parameter. Granite 4.2
       ignores the parameter in LM Studio; SEED keeps its thinking short by ending each question
       with the ``{reasoning effort: low}`` marker its chat template reads, unless this is
       ``medium`` or ``high``.
   * - ``SEED_AGENT_DEFAULT_KNOWLEDGE_DIR``
     - (empty)
     - Folder of extra reference files offered as defaults beside the bundled ones.
   * - ``SEED_AGENT_MAX_UPLOAD_MB``
     - ``100``
     - Largest reference file an owner can upload.
   * - ``SEED_AGENT_MAX_PDF_PAGES``
     - ``2000``
     - Pages read of a PDF; later pages are not searched.
   * - ``SEED_AGENT_INDEX_TIME_LIMIT``
     - ``900``
     - Seconds a Celery worker may spend reading one file before it is marked failed.
   * - ``SEED_AGENT_THREAD_WHEN_EAGER``
     - ``true``
     - With eager Celery, read reference files in a thread so requests return at once.

Data stays on the computer by default: SEED refuses to send prompts to any server that is not on
``localhost``/``127.0.0.1`` unless its host name is listed in ``SEED_AGENT_ALLOWED_HOSTS``, and
ignores proxy environment variables. Deploying against a hosted model (for example on AWS) is
configuration only (URL, model ids, key, allowed host); this guide will describe it separately.

Reference library (TKBL and TRMs)
---------------------------------

Every organization has its own agent, created blank when the organization is created. Its owner
opens **Organizations > Agent Documents** to:

* turn the agent on or off for the organization, and choose whether answers about properties draw
  on the reference library;
* choose what members can use: questions about a property, questions about the inventory, and
  efficiency measure advice (a part that is off is hidden, and its endpoint answers 404);
* see the model the server uses (chat and embedding models, local or remote, and whether semantic
  search is on), which only the server's administrator can change;
* see the documents already added, with their status, passages ("contexts"), estimated tokens, and
  how many are embedded, and reread or delete any of them;
* **Add documents**, under that table. A window explains what adding does (the documents become
  this organization's reference library, which the agent searches to cite measures and how savings
  are estimated; they are copied into this organization only and read in the background) and offers:

  * the **default TKBL data**, the ESTCP Technology Knowledge Base Library from the ``tkbl``
    package: BuildingSync energy efficiency measures, ESTCP demonstration projects, federal green
    procurement products and federal building performance standard measures, by UNIFORMAT system;
  * the **default TRM data**, the New York State Technical Resource Manual v13 bundled with SEED
    (``backend/seed/agent/defaults``; see the README there for where it came from), plus any files
    in ``SEED_AGENT_DEFAULT_KNOWLEDGE_DIR``;
  * **your own file** (``.pdf``, ``.docx``, ``.txt``, ``.md``, ``.json``, ``.csv``), as a TRM or as other
    reference material. JSON exports and CSV files become one passage per measure or row.

Sources are read in the background (a thousand-page manual takes a few minutes to embed) and are
searchable by keyword as soon as they show as indexed. A property question then also retrieves the
best passages of the library, which the model must label as references and keep apart from the
building's own data.

The page's **Reading property documents** section counts the documents of the buildings the user
may see by status, lists those that failed (or never finished) with their property, and lets the
owner retry each, read the unread and failed ones, or read everything again. **Read the whole
library again** does the same for the reference library.

When the SEED server has not been set up for the agent, the page says so instead, and asks the
user to contact the administrator with the steps in the next section. It also warns when the
agent is set up but its model server cannot be reached.

Superusers also have **Organizations > Agent Admin**:

* **Server**: every ``SEED_AGENT_*`` setting, read-only (they are environment variables, and the
  API key shows only as set or not), the model server, how many passages have vectors from another
  embedding model, a **Test connection** button, and reading every organization's files.
* Every organization's agent size (counts only), with actions to switch an organization's agent
  off (its owners can't switch it back on) and to read its unread files.
* The **tokens the agent has spent**, per organization and per user, over the last 7, 30, 90 or
  365 days or all time. See `Token usage`_.

Token usage
-----------

Every question to the agent (about a property, about the inventory, or for efficiency measures)
records the tokens the model server spent on it, for the organization it was asked in and the user
who asked: prompt tokens (what was sent to the model), completion tokens (what it wrote), and
embedding tokens (searching the documents). Reading an uploaded document or reference source
records its embedding tokens, for the user who added the source, or for the organization alone when
nobody is known (documents uploaded to a building). One row is kept for each question, with the
number of calls it made; no question, answer, or document text is kept.

Servers report their own token counts. When a server leaves them out (or, like LM Studio for
embeddings, sends zeros), SEED estimates them from the length of the text (about four characters per
token) and marks the row, and the Agent Admin tables show how many requests were estimated. A
reader that leaves in the middle of an answer is still charged for what was generated. If a user is
deleted, their rows stay and are shown without a name; deleting an organization deletes its rows.

Only superusers see the tables. Owners and members of an organization cannot, and no organization
sees another's use.

Setting up the server (for administrators)
------------------------------------------

The agent needs the server to be set up once; owners then add each organization's documents. The
steps the page gives to users who find it not set up:

1. Install and start a model server that speaks the OpenAI API on the SEED server (for example LM
   Studio or Ollama), and load a chat model and an embedding model in it.
2. Set ``SEED_AGENT_ENABLED=true`` in the environment of the SEED web server. If the model server
   is not at ``http://127.0.0.1:1234/v1``, also set ``SEED_AGENT_LLM_URL`` (and
   ``SEED_AGENT_CHAT_MODEL`` and ``SEED_AGENT_EMBED_MODEL`` to choose the models).
3. Restart the SEED web server and its Celery workers.
4. Ask an organization owner to open **Organizations > Agent Documents** and add the documents.

5. Read the documents uploaded before the agent was on (and, after changing the embedding model,
   everything again):

   .. code-block:: bash

       uv run python manage.py agent_index            # never read, failed, or stuck
       uv run python manage.py agent_index --all      # everything
       # --org ID (repeatable), --documents or --knowledge only, --sync to read without Celery

   A read that has not finished after twice ``SEED_AGENT_INDEX_TIME_LIMIT`` is shown as failed, so it
   can be read again.

The sections below on running it locally and on the settings describe each of these in detail.

**Nothing an organization adds is shared with another.** Each organization that adds a default
source gets its own copy; since a default is the server's public text, it is read once per version
and its passages are copied to the next organization that adds it. Passages are only read through
their own organization, and deleting a source deletes its passages and uploaded file. Sharing a library between a parent organization and
its sub-organizations is a possible later option, not a feature yet.

How it works
------------

Property questions
    Uploaded documents are split into overlapping passages (with page numbers for PDFs) and
    BuildingSync or HPXML files into "Element > Child: value" lines per part (Sites, Measures,
    Reports), read without resolving entities; a file merged onto another property state reuses
    what was read. Passages are embedded when an embedding model is available. A question is
    rewritten into search queries by the model; keyword search (PostgreSQL full text, on a stored
    and indexed vector) and semantic search (cosine similarity of embeddings, kept in memory between
    questions for a large library) each rank the passages, and the rankings are fused with reciprocal rank fusion.
    The best passages, with their neighbours, and the property's record go to the model as
    numbered sources that it must cite. Credentials such as passwords and tokens are masked before
    text reaches the model.

Inventory questions
    The model never writes queries. It chooses fields from the organization's own columns (and the
    meter based ``summer_energy``, ``winter_energy``, ``spring_energy``, ``fall_energy`` and
    ``annual_energy`` in kBtu, or ``energy_use`` with a list of months) and operators
    from a fixed list, and replies with JSON. SEED validates that plan, turns relative words such as
    "large" into numbers (the top 10% of the buildings that have a value), and filters through
    the same code as the inventory grid, so numbers use the organization's display units. The model
    then summarizes the computed facts. The answer includes the grid's filter model, so the grid
    shows exactly the buildings that were found.

    Questions about seasons or months ("which buildings have large summer energy use?", "...used
    the most energy in July?") are answered from the buildings' meter readings, and the answer
    says what it assumed: the months (summer is June to August), the period of readings used, how
    many buildings have readings, and that energy use is the total over all energy meters, not per
    square foot. When no building has readings for those months in the selected cycle, the closest
    year that has them is used, and the answer says so. See the notes under *Limits* for how
    readings are counted.

    Open questions about what buildings *have* ("which buildings have boilers?") use the plan's
    ``search`` field. The model only chooses the words (with plurals and synonyms); SEED looks for
    them in the buildings' recorded elements, recorded measures and the text of their uploaded
    documents and BuildingSync files, among the buildings the user may see. Searches combine with conditions on columns.
    Each match carries its evidence (the element, the measure, or the document with the passage),
    which is shown with the result and given to the model, and a filter by building ids is
    applied to the grid, as for meter based questions.

    A result that is applied to the grid stays there when the user leaves the list and comes back.
    Filters on columns are saved with the user's other grid filters. A filter by building ids is
    kept for the browser tab only, since it lists the buildings that were found at that time:
    changing the cycle or organization, applying another result, or removing the "Agent result"
    chip clears it.

Energy efficiency advice
    The property's **Recommend measures** action. It reads the property's Uniformat-coded
    elements (``Element``) and orders its systems by remaining service life, then age. Without
    elements it assumes the systems of a typical commercial building and says so. The candidate
    measures of those systems come from the ESTCP TKBL (BuildingSync EEMs, the ``tkbl`` package)
    by a plain lookup, with no model involved. Passages of the property's own documents and of
    the organization's reference manuals (TRMs and uploads) are found as for questions. The
    model then ranks the candidates from the numbered sources only, ties each to this building's
    components, cites them, and gives savings figures only where a source states them. SEED
    itself appends the catalog by system and the missing building data, so they do not depend on
    the model. The detailed version, for engineers, goes through everything the manuals give for
    each measure (savings of every type, factors, baselines, measure life, costs, verification),
    computes a figure only when every input is in the building's data or the sources (otherwise
    "cannot be calculated yet", with the missing inputs), and ends with an action plan. A
    structured ``advisor`` event carries the components, candidates, recorded measures and gaps
    for other tools.

Data isolation
--------------

* Every request resolves one organization and checks the user's role and access level, as other
  v4 endpoints do (``requires_viewer`` to ask, ``can_modify_data`` to reread documents).
* Property questions read passages only through the property in the URL, after checking that it
  belongs to the organization and the user's access level. No endpoint takes a document or passage
  id from the client.
* Energy efficiency advice reads the same way: the property's elements, recorded measures and
  documents through the property in the URL, and the organization's own reference library. The
  TKBL candidates are public reference data from the ``tkbl`` package, not organization data.
* Inventory questions search only the property views of the chosen cycle that the user's access
  level instance may see, and the cycle must belong to the organization. The model sees column
  names and the matching buildings' values, never other organizations' or other access levels'
  data. A search of elements, measures and documents reads only through those property views, and
  masks credentials in the evidence it returns.
* Model replies are never executed: they are validated against the field and operator lists first.
* The reference library is per organization: sources and passages belong to one organization,
  retrieval filters on it, other organizations' sources cannot be listed, changed or removed
  (they are as good as missing), and only owners change the library.
* Questions about one building read only that building's record, elements, recorded measures,
  meters and documents. Neighbouring passages are found by document and passage number inside the
  building's own passages, never by id order, so one building's last passage cannot bring in the
  next building's first. The server keeps no conversation: the browser sends it with each question
  and starts a new one when the building (or organization) changes.
* The agent settings page counts only the documents of the buildings the user may see.
* Document text and the evidence of a search are treated as untrusted in every prompt, and the
  model has no tools.
* Switching the agent off for an organization also keeps its documents and reference sources
  away from the model server: they are not read or embedded while it is off, and switching it on
  again reads what was skipped. Credentials are masked before text is embedded, as before prompts.
* The reference library belongs to the whole organization, not to an access level: anyone who may
  ask about a property can get passages of it in an answer. Owners should not add material meant
  for only part of the organization.
* Uploaded reference files are kept under ``agent_knowledge/<organization id>/``, are never served
  by the media endpoint, and are deleted with their source, also when an organization is deleted.
* Errors shown to users never include the model server's address, credentials, or replies (the log
  keeps the status code only), and the client does not follow redirects, which would carry the
  prompt and the API key elsewhere.
* Logs record the user, organization, and counts, never questions or document text.
* Token usage is counts only (see `Token usage`_), is kept for the organization and user it was
  spent for, and is returned only to superusers.

API
---

All endpoints are under ``/api/v4/agent/`` and take ``organization_id``. See the OpenAPI schema
for details. Questions stream newline-delimited JSON events: ``status``, ``sources``, ``token``,
``result`` (inventory questions; it carries ``evidence`` for searches), ``advisor`` (energy efficiency advice), ``done``, and ``error``.

* ``GET status/``
* ``GET property_views/{id}/documents/``
* ``POST property_views/{id}/documents/reindex/``
* ``POST property_views/{id}/ask/``
* ``POST property_views/{id}/advise/``: ``{"detail": true}`` asks for the technical version
* ``POST inventory/ask/``
* ``GET`` and ``PUT config/``: the agent's switches, reference sources with sizes, and the defaults on offer
* ``POST knowledge/defaults/``, ``POST knowledge/upload/``, ``DELETE knowledge/{id}/``,
  ``POST knowledge/{id}/reindex/``: owners only
* ``GET admin/usage/``: every organization's agent size, superusers only (takes no ``organization_id``)
* ``GET admin/token_usage/``: the tokens spent by each organization and by each user in each
  organization, superusers only (takes no ``organization_id``). ``?days=N`` (1 to 3650) limits it to
  the last N days; leave it out for all time

Testing
-------

Most agent tests use a scripted stand-in for the model (``seed/tests/test_agent.py`` and
``seed/tests/test_agent_knowledge.py``), so they run anywhere and check the plumbing exactly:
isolation, permissions, filters, retrieval, sizes. ``seed/tests/test_agent_metering.py`` checks the
token counts against a small model server that runs inside the test (so reported and missing usage,
streamed replies and readers that leave are real HTTP), and the superuser-only usage tables.

``seed/tests/test_agent_live.py`` runs a **real model**. It skips unless ``SEED_AGENT_LIVE_LLM=1``
is set and the model server answers, so CI and ordinary runs never need one:

.. code-block:: bash

    SEED_AGENT_LIVE_LLM=1 uv run python manage.py test seed.tests.test_agent_live \
        --settings=config.settings.test --keepdb --parallel=1

It uses the ``SEED_AGENT_*`` settings (by default LM Studio with an instruct model and the
nomic embedding model loaded, as in the setup above) and takes a few minutes. A model's wording
varies, so the tests check what must hold whatever the wording, and ask again once if an answer
misses a required fact. They cover:

* the server chatting, streaming, and embedding, and the status endpoint;
* property answers that come from an uploaded document (the facts, the ``[n]`` citations of
  sources it was given, follow-up questions, the property record, saying so when the documents
  don't cover a question);
* safety: instructions inside a document are not followed, and a password in a document reaches
  neither the prompt nor the answer;
* the reference library: a manual and the TKBL catalog are cited, the owner can leave them out, and
  another organization's library never appears;
* inventory questions: "EUI over 100" becomes the right grid filter and finds the right buildings,
  "large summer energy use" uses meter data (not the annual total), as do winter and single
  months, "offices or hospitals in Denver", follow-ups, access levels and other organizations'
  buildings, and nonsense;
* the HTTP API end to end: adding and uploading knowledge, reading it with real embeddings, a
  streamed question, and the usage numbers the admin page shows.

Relationship to the seed-agent project
--------------------------------------

The separate ``seed-agent`` project is a command-line tool that talks to any SEED over its REST API. What
belongs in SEED itself is what works on SEED's own data and benefits from its organization and access
level scoping; what stays there is what serves other deployments, contracts, or documents.

.. list-table::
   :header-rows: 1
   :widths: 30 18 52

   * - seed-agent piece
     - Where
     - Why
   * - Retrieval over TRM and TKBL text (``rag/``)
     - In SEED
     - Done: PostgreSQL full text plus embeddings, per organization, with no index files.
   * - TKBL candidates by Uniformat code (``measures.py``)
     - In SEED
     - ``seed/agent/measures.py``. A deterministic lookup; ``tkbl`` is already a dependency.
   * - Building normalization and Uniformat inference (``building.py``)
     - In SEED
     - ``build_profile`` reads ``Element``, ``PropertyMeasure`` and meters in process, so the REST client
       is not needed and the data is scoped by organization and access level.
   * - Options advisor (``evaluate.py``): summary and detailed reports
     - In SEED
     - ``seed/agent/advisor.py``, with the prompts ported and cited by source number.
   * - Intent routing, topic maps and question-to-measure ranking for ``ask``
     - Not yet
     - A library-wide "ask the manuals" question (no property) is a possible follow-up. The advisor and
       property questions do not need routing.
   * - Language model providers (Azure OpenAI, OpenAI, Ollama, offline)
     - In SEED, in part
     - Any OpenAI-compatible server (LM Studio, Ollama, OpenAI, vLLM) works. An Azure OpenAI or Bedrock
       adapter belongs with the AWS deployment work (``LanguageModel`` is the seam).
   * - ESCO RFP generator (``rfp.py``, Word and PDF)
     - Stays in seed-agent
     - It is contract-adjacent text (guarantee, financing and M&V boilerplate, a named advisory firm, the
       federal ESPC framing and 179D screening) in two parallel renderers of about 1,500 lines, reading
       column conventions of one 179D portal and needing a savings model SEED does not have. It does not
       belong in a general product. It can consume SEED's ``advisor`` event as its input.
   * - Command line, ``py-seed`` client, ``--instance`` profiles, demo script, sample data
     - Stays in seed-agent
     - They serve use against remote SEED instances and presentations, not SEED itself.

Limits
------

* Energy efficiency advice ranks systems by remaining service life and age only. It does not use
  the condition index to order them (SEED does not say which direction is worse), but passes it to the
  model as recorded. It lists and ranks measures; it does not compute savings, costs or paybacks except
  as the detailed version's cited arithmetic, and says so when inputs are missing.
* Advice for a property with no elements assumes a typical commercial building's systems.
* Inventory questions cover properties (not tax lots), one cycle at a time. Conditions combine
  with AND; one text field can match any of several words (``contains_any``).
* A search finds words, not meaning: in elements and measures it matches inside longer words, in
  documents it matches words in any form ("boiler" finds "boilers"), and it relies on the model to
  list synonyms. It reads elements, recorded measures and document text,
  not the free text of columns (use a column condition for those). What it finds is what the
  records say, not what is installed today, and "without boilers" means that none was found: a
  building with no records may have one.
* Energy use from meter readings is the total of every energy meter of a building (all fuels, in
  kBtu, not per square foot); cost, water and weather meters count for nothing, nor does energy
  a meter sends away (exported, or returned to a service). Summer is June to August, winter is
  December to February, spring is March to May and fall is September to November (the northern
  hemisphere's), in the server's time zone. A reading is shared among the calendar months it
  covers in proportion to the time in each, so billing periods that don't match the calendar, and
  readings that cover a year, are counted in the right months. A building counts only if its
  readings cover at least half of each of the months asked about; the others are left out (and
  the answer says how many), so that a building with missing readings is not taken for one that
  uses little. The months are those within the selected cycle: the first year of a cycle that is
  longer than a year, and the calendar year a shorter cycle begins in.
* Scanned PDFs have no text and are reported as unreadable; DXF drawings are not read.
* Answers come from a language model and can be wrong. They cite sources, and filters show how
  the question was interpreted.
