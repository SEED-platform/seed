SEED Agent
==========

The SEED Agent answers questions in plain language with a language model, in the new Angular UI:

* **Query Agent** on a property's detail page answers questions about the property from its
  record, its uploaded documents (PDF, Word, OSM and IDF files, such as feasibility reports) and
  its BuildingSync or HPXML files, citing the document and page. Its **Recommend measures**
  action ranks energy efficiency measures for the building.
* **Ask the agent** on the properties inventory page answers questions about a cycle's buildings
  ("which buildings have an EUI over 100?", "...large summer energy use?", "...have boilers?",
  "...complied and have over 100,000 ft²?"), and applies the matching filter to the grid.

The agent is off by default. It needs a model server that speaks the OpenAI API (LM Studio,
Ollama, vLLM, llama.cpp or a hosted endpoint), and SEED's Celery workers read the documents.

Run it locally
--------------

With `LM Studio <https://lmstudio.ai>`_ (open it once, then run ``~/.lmstudio/bin/lms bootstrap``):

.. code-block:: bash

    make llm-models   # download the chat model and nomic-embed-text-v1.5 (once)
    make llm          # start LM Studio on 127.0.0.1 and load both, with a 16k context
    make dev-agent    # like `make dev`, with the agent enabled against them

The default chat model (Granite 4.2, MLX) runs on Apple silicon only. Elsewhere, set
``AGENT_LLM_MODEL`` and ``AGENT_LLM_KEY`` to a GGUF build, or run another server and set
``SEED_AGENT_LLM_URL``. Then open a property, upload a document, and open **Query Agent**.

In Docker, point the agent at a model server on the Docker network or the host, which may use
plain http only if it is listed in ``SEED_AGENT_ALLOW_HTTP_HOSTS`` and resolves to a private address::

    SEED_AGENT_ENABLED=true
    SEED_AGENT_LLM_URL=http://ollama:11434/v1
    SEED_AGENT_ALLOW_HTTP_HOSTS=ollama,host.docker.internal

``docker-compose.yml`` passes the ``SEED_AGENT_*`` variables to the web and Celery containers.

Settings
--------

Environment variables, read in ``config/settings/common.py``. They are shown read-only to
superusers; only the server's administrator can change them.

.. list-table::
   :header-rows: 1
   :widths: 36 24 40

   * - Variable
     - Default
     - Meaning
   * - ``SEED_AGENT_ENABLED``
     - ``false``
     - Turns the agent on; its endpoints answer 404 when off.
   * - ``SEED_AGENT_LLM_URL``
     - ``http://127.0.0.1:1234/v1``
     - The model server.
   * - ``SEED_AGENT_CHAT_MODEL``, ``SEED_AGENT_EMBED_MODEL``
     - (first listed), nomic-embed
     - Model ids. No embedding model means keyword search only.
   * - ``SEED_AGENT_API_KEY``
     - (empty)
     - Bearer token, for servers that need one. Never shown.
   * - ``SEED_AGENT_ALLOWED_HOSTS``
     - (empty)
     - Remote hosts that may receive SEED data, over https only.
   * - ``SEED_AGENT_ALLOW_HTTP_HOSTS``
     - (empty)
     - Private hosts reached over http (a Docker service), refused if public.
   * - ``SEED_AGENT_REASONING_EFFORT``
     - (empty)
     - Sent as ``reasoning_effort``; ``none`` for reasoning models such as gemma-4-e4b.
   * - ``SEED_AGENT_TIMEOUT_SECONDS``
     - ``300``
     - Timeout of a request to the model server.
   * - ``SEED_AGENT_STATUS_CACHE_SECONDS``
     - ``30``
     - How long the status reuses what the model server said.
   * - ``SEED_AGENT_THROTTLE_RATE``
     - ``20/minute``
     - Questions per user, all kinds together. Empty for no limit.
   * - ``SEED_AGENT_MAX_STREAMS_PER_ORG``
     - ``3``
     - Answers an organization can stream at once (more get 429). ``0`` for no limit.
   * - ``SEED_AGENT_MAX_UPLOAD_MB``, ``SEED_AGENT_MAX_PDF_PAGES``
     - ``100``, ``2000``
     - Largest reference upload; pages read of a PDF or Word document.
   * - ``SEED_AGENT_INDEX_TIME_LIMIT``
     - ``900``
     - Seconds to read one file; after twice that, a read counts as failed.
   * - ``SEED_AGENT_DEFAULT_KNOWLEDGE_DIR``
     - (empty)
     - Extra reference files that owners can add as defaults.

**Where data goes.** Prompts and embeddings carry text from SEED, including any personal data in
uploaded documents. SEED sends them only to a model server on the same computer, a private host in
``SEED_AGENT_ALLOW_HTTP_HOSTS``, or an https host in ``SEED_AGENT_ALLOWED_HOSTS``; it ignores proxy
settings and does not follow redirects. The URL is the administrator's, so its address is checked
when a request starts, not pinned for it. Before allowing a remote host, make sure its terms fit the
data.

Owners and superusers
---------------------

An organization owner's **Organizations > Agent Documents** page:

* turns the agent on or off, and each part of it for members (property questions, inventory
  questions, efficiency advice; a part that is off is hidden and its endpoint answers 404);
* chooses whether answers use the reference library, and adds to it: the ESTCP TKBL catalog, the
  bundled New York State TRM v13, files from ``SEED_AGENT_DEFAULT_KNOWLEDGE_DIR``, or its own files
  (``.pdf``, ``.docx``, ``.txt``, ``.md``, ``.json``, ``.csv``, checked by content);
* shows the model in use, the library's and documents' sizes, the month's tokens against the budget
  (warned at 80%), and how reading went, with a retry for each document that failed.

A superuser's **Organizations > Agent Admin** page shows every setting, tests the connection, reads
any organization's files, switches an organization's agent off (its owners can't undo it), sets an
organization's **monthly token budget** (at 100% the agent refuses until next month), and lists the
tokens spent by organization, user and kind of request.

To read files uploaded before the agent was on, or everything after changing the embedding model:

.. code-block:: bash

    uv run python manage.py agent_index          # never read, failed, or stuck
    uv run python manage.py agent_index --all    # everything
    # --org ID (repeatable), --documents or --knowledge only, --sync to read without Celery

How it works
------------

Property questions
    Documents are split into overlapping passages (by page for PDFs and Word documents);
    BuildingSync and HPXML files into "Element > Child: value" lines. The model rewrites the
    question into search queries; keyword search (an indexed PostgreSQL full-text vector) and
    semantic search (embeddings) rank the passages, fused by reciprocal rank. The best passages and
    the property's record go to the model as numbered sources it must cite. A document marked as a
    feasibility report is cited as one, and the advisor prefers its findings.

Inventory questions
    The model never writes queries: it picks fields from the organization's columns (and meter
    metrics such as ``summer_energy``) and operators from a fixed list. SEED validates the plan,
    turns words like "large" into numbers (the top 10%), filters through the inventory grid's own
    code, and returns the grid's filter. Searches ("have boilers") look in elements, measures,
    documents and BuildingSync files, with the evidence for each match. Label conditions use the
    organization's own labels (the model picks the closest, "complied" for "Compliant"): any of
    several labels, none of them, or several that must all apply. Searches, labels and meter
    metrics are shown in the grid as the buildings found, with the column conditions as its filter.

Reports across access levels
    A question can instead ask for a report on one text column (property type, or any other text
    column of the organization), by access level. A *breakdown* ("at the X1 access level, give me a
    breakdown of property types", "list the property types at each access level") counts the
    column's values for each instance of a level, one table for a named level or one for every
    level below the root. A building is counted in the instance of the level that it is in, as the
    grid's access level columns show; buildings assigned above the level are counted apart, not in
    its table. *Inconsistencies* ("list inconsistencies in property type across all the access
    levels") finds the values written differently for what looks like the same thing, and the
    instances that use each way of writing it. SEED finds differences in case, punctuation,
    spacing, plurals, word order and near spellings itself; the model only says which of the
    remaining values mean the same ("Multifamily" and "Multi-Family Housing"), and a reply that
    names a value it was not given is ignored. Without a model that can answer, the formatting and
    spelling differences are still reported, with a note. The model never counts: SEED does, from
    the buildings the user's own access level can see, narrowed by any conditions in the question
    ("buildings over 100,000 ft²"). A report is shown as tables, not as a filter of the grid.

Efficiency advice
    The building's Uniformat elements give its systems, ordered by remaining life; the TKBL gives
    their candidate measures, with no model involved; the documents and library give the evidence.
    The model ranks the candidates from those sources only, and SEED appends the catalog and the
    missing data itself.

Data isolation
--------------

* Every request checks the organization, the user's role and access level, as other v4 endpoints.
  Passages are read only through the property (and view) in the URL; no endpoint takes a passage id.
* Inventory questions read only the chosen cycle's views that the user's access level may see.
* A reference source, its file (under ``agent_knowledge/<organization id>/``, never served) and its
  passages belong to one organization. A server default is public text, read once per version and
  copied to each organization that adds it. The library is shared within the organization across
  access levels, so owners should not add material meant for part of it.
* Model replies are validated, never executed; document text is untrusted in every prompt, and
  credentials are masked before text is embedded or sent. An inconsistencies report sends the
  model only the distinct values of one column (not their counts, buildings or places), masked in
  the same way.
* An organization with the agent off sends nothing to the model server.
* Errors never show the model server's address, key or replies to users; only owners and
  superusers are told why the agent is unavailable. Logs and token usage keep counts, never text.

Limits
------

* Inventory questions cover properties, one cycle at a time; conditions combine with AND.
* Meter-based energy use is the total of every energy meter (all fuels, kBtu, not per square
  foot), shared among the calendar months each reading covers. A building counts only if its
  readings cover half of each month asked about. Seasons are the northern hemisphere's; the months
  are those of the cycle's first year, or the closest year with readings, as the answer says. Only
  whole calendar months are measured, so a cycle that does not begin and end on the first of a month
  is read as the whole months nearest its dates, which the answer also says. A reading counts for
  every month it covers, so a year with only an annual bill is still found.
* A search finds words, not meaning, and "without boilers" means none was recorded.
* Scanned PDFs have no text, and DXF drawings are not read.
* Answers come from a language model and can be wrong; they cite their sources.

Testing
-------

The agent's tests (``seed/tests/test_agent*.py``) use a scripted model and run anywhere;
``test_agent_metering.py`` runs a small HTTP model server inside the test. ``test_agent_live.py``
runs a real model and skips unless ``SEED_AGENT_LIVE_LLM=1`` is set and the server answers:

.. code-block:: bash

    SEED_AGENT_LIVE_LLM=1 uv run python manage.py test seed.tests.test_agent_live \
        --settings=config.settings.test --keepdb --parallel=1

A model's wording varies, so the live tests check what must hold whatever it is, and ask again once
when an answer misses a required fact.
