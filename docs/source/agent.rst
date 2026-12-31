SEED Agent
==========

The SEED Agent answers questions in plain language with a language model, in the new Angular UI:

* **Agent-Assisted Analysis** on a property's detail page answers questions about the property from its
  record, its uploaded documents (building energy models, feasibility and audit reports, and
  other documents: see below) and its BuildingSync or HPXML files, citing the document and page.
  Its **Recommend measures** action ranks energy efficiency measures for the building.
* **Ask the agent** on the properties inventory page answers questions about a cycle's buildings
  ("which buildings have an EUI over 100?", "...large summer energy use?", "...have boilers?",
  "...complied and have over 100,000 ft²?"), and applies the matching filter to the grid.

The agent is off by default. It needs a model server that speaks the OpenAI API (LM Studio,
Ollama, vLLM, llama.cpp or a hosted endpoint) or Amazon Bedrock, and SEED's Celery workers read the
documents.

Run it locally
--------------

With `LM Studio <https://lmstudio.ai>`_ (open it once, then run ``~/.lmstudio/bin/lms bootstrap``):

.. code-block:: bash

    make llm-models   # download the chat model and nomic-embed-text-v1.5 (once)
    make llm          # start LM Studio on 127.0.0.1 and load both, with a 16k context
    make dev-agent    # like `make dev`, with the agent enabled against them

The default chat model (Granite 4.2, MLX) runs on Apple silicon only. Elsewhere, set
``AGENT_LLM_MODEL`` and ``AGENT_LLM_KEY`` to a GGUF build, or run another server and set
``SEED_AGENT_LLM_URL``. Then open a property, upload a document, and open **Agent-Assisted Analysis**.

In Docker, point the agent at a model server on the Docker network or the host, which may use
plain http only if it is listed in ``SEED_AGENT_ALLOW_HTTP_HOSTS`` and resolves to a private address::

    SEED_AGENT_ENABLED=true
    SEED_AGENT_LLM_URL=http://ollama:11434/v1
    SEED_AGENT_ALLOW_HTTP_HOSTS=ollama,host.docker.internal

``docker-compose.yml`` passes the ``SEED_AGENT_*`` variables to the web and Celery containers.

Use Amazon Bedrock
------------------

Set the same values for the web server and its Celery workers::

    SEED_AGENT_ENABLED=true
    SEED_AGENT_LLM_URL=bedrock://us-east-1
    SEED_AGENT_CHAT_MODEL=us.anthropic.claude-haiku-5-5
    SEED_AGENT_EMBED_MODEL=amazon.titan-embed-text-v2:0
    SEED_AGENT_REASONING_EFFORT=medium

* The chat model is a model or inference profile id from Bedrock. The embedding model must be an Amazon
  Titan text model, or empty for keyword search only. The documents have to be read again after
  changing it.
* ``SEED_AGENT_API_KEY``, ``SEED_AGENT_ALLOWED_HOSTS`` and ``SEED_AGENT_ALLOW_HTTP_HOSTS`` are not used: the
  ``bedrock://`` URL itself allows SEED to send its data to AWS.
* SEED signs in with the usual AWS credentials (a role, a profile or keys), which need
  ``bedrock:InvokeModel`` and ``bedrock:InvokeModelWithResponseStream`` for these models. In a Kubernetes pod
  with its own role, the agent uses the role, not the AWS keys that SEED has for sending email.
* Claude models think before they answer, and the thinking is billed as output. Use ``medium``: with
  ``low``, Claude Haiku 5.5 failed to turn some inventory questions into filters. ``none`` turns thinking off.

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
     - The model server, or ``bedrock://`` and an AWS region.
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
``SEED_AGENT_ALLOW_HTTP_HOSTS``, an https host in ``SEED_AGENT_ALLOWED_HOSTS``, or Amazon Bedrock with a
``bedrock://`` URL. Except for Bedrock, it ignores proxy settings and does not follow redirects. The URL is the administrator's, so its address is checked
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
  (warned at 80%), and how reading went, with a retry for each document that failed;
* shows **Questions the agent can answer** (owners only; ``GET /api/v4/agent/questions/``): the
  catalog below as a map in two tabs, the questions about the whole portfolio (the inventory agent)
  and those about one building (the property agent), by topic. Each question says whether the
  organization's data supports it (*Available*), what it lacks (*Needs more data*, naming the meter
  readings, documents, labels or columns missing), or that it is not built yet, and which questions
  it leads on to. The list can be searched, and narrowed to the questions the data supports. A second
  view draws diagrams of how the questions lead on: the topics round a wheel, with arrows where a
  question of one leads on to a question of another (the chosen topic's arrows highlighted); a
  question with those that lead to it and those it leads on to, and why; and the kinds of data
  (meter readings, documents, columns) whose absence blocks the most questions. It describes the
  agent: nothing in it is read to answer, and what it says of the data is whether the organization has
  some, anywhere, not how much. Questions a reviewer rejected are left out, and who reviewed what is not shown.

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

    A property's documents are of four kinds, which the upload dialog offers with the files each
    takes: a **Building energy model** (.idf, .osm), a **Feasibility Report** (.docx, .pdf), an
    **Audit Report** (.xml, .pdf, .docx) and **Other** (.txt, .md, .docx, .pdf). The agent reads all
    of them (an XML audit report as BuildingSync files are read: no entities or DTDs), and cites a
    document with its kind ("Audit Report: audit.pdf"). A document uploaded without a kind (the
    legacy UI, or the API) gets one from its file: a model, an audit report for .xml, or Other,
    which also takes the .dxf files the legacy UI uploads.

    The page lists the documents and files beside the conversation, each with whether the agent has
    read it, and an **Open** and a **Download** link. Download saves the file. Open shows a PDF in
    a new tab and a text file (.txt, .md, .xml, .idf, .osm, .dxf) as plain text; other files
    (Word documents) are only downloaded. A file is always typed as a PDF or as text, never as the
    web page or image it may claim to be, because members can upload files. Both fetch the file with
    the user's sign-in, so the file is served only to those with access to the property.

    A question that asks to plot a value over time ("plot site EUI over the cycles", "chart gross
    floor area over time") is answered with a line chart for each value (up to three) and a
    sentence on what it shows, not from the sources. The model only chooses which numeric columns
    the question is about, from the property's likeliest ones, and its reply is checked against
    them; if it cannot answer, the columns the question names are used. SEED reads the value from
    the property's view in each cycle it is in, shown in the organization's units and earliest
    cycle first, and writes the sentence itself: the first and last values, the change, the lowest
    and highest, and the cycles without a value. A question that only says "over time", and names
    no column, is answered from the sources as any other.

    A question that asks where the building sits among similar buildings ("where does this building
    fit among similar buildings?", "how does this building compare with national benchmarks?") is
    answered with a curve and a sentence, with no model: SEED reads the building's site EUI, property
    type, gross floor area and year built. The curve is the distribution of site EUI of the buildings
    of that property type, size and age in the ENERGY STAR Data Explorer data that SEED holds
    (``/api/v3/benchmark_data/site_eui/``, 2023). The data holds only five percentiles (5th, 25th,
    50th, 75th and 95th) for each type, so SEED draws a smooth curve from them: the percentile of
    the building is read from the percentiles themselves (exact at each of them, smooth between), and
    the curve drawn is that distribution averaged a little, so that the ups and downs of a few hundred
    buildings are not drawn as peaks. A line marks
    the building and a sentence says how much of the buildings use less energy per square foot than
    it does, and what the median and the middle half are. Everything is in the organization's units.
    A row of the data needs at least 30 buildings. When its own size or age has too few, the row of
    every size, then every age, is used, and the answer says so; when its type has too few, its
    category is used. Climate zone and weekly hours are not used (every one is included). The data
    covers 46 property types (Office, Retail Store, Restaurant, Worship Facility, College/University
    and so on) and has none for K-12 schools, hotels, multifamily housing or hospitals, among others:
    a building of a type it lacks is told so, and is never compared with another type.

Inventory questions
    The model never writes queries: it picks fields from the organization's columns (and meter
    metrics such as ``summer_energy``) and operators from a fixed list. SEED validates the plan,
    turns words like "large" into numbers (the top 10%), filters through the inventory grid's own
    code, and returns the grid's filter. Searches ("have boilers") look in elements, measures,
    documents and BuildingSync files, with the evidence for each match. Label conditions use the
    organization's own labels (the model picks the closest, "complied" for "Compliant"): any of
    several labels, none of them, or several that must all apply. Searches, labels and meter
    metrics are shown in the grid as the buildings found, with the column conditions as its filter.

    After an answer, the inventory panel offers up to three follow-up questions to click (the
    request's ``suggest`` option, which costs one more model call). They are sent after the
    answer's ``done`` event, so the answer is never held up for them. The model is told what the
    agent can answer, and sees only the question, how many buildings were found, the conditions
    and the names of the fields and access levels, never building names or values. It says the
    kind of each question (filter, search or report) and, for a report, its field, which SEED
    checks: a report must be on a text field that has a few different values among the buildings
    (not a name or an id), and only a report is about breakdowns or inconsistencies. Questions
    that are too short or long, repeated, or already asked in the conversation are dropped, and if
    the model cannot think of any, none are offered.

    Neither the questions offered before the first one is asked (``GET
    /api/v4/agent/inventory/examples/``) nor the follow-ups go beyond what the buildings the user
    may see have the data for. Energy use is only offered when at least three buildings, and a
    tenth of them, have a year of meter readings; a column only when that many have a value; a
    search ("which have boilers") only for equipment that at least three buildings' elements,
    measures, documents or files mention; and reports only when the organization has access
    levels. The model is not shown examples of what is left out, and a suggestion that asks for it
    anyway is dropped. The slow part of this (the meter readings and the records) is kept for five
    minutes.

    When the grid is filtered (by its filters, its labels, or an earlier answer's buildings), the
    panel offers **Only the buildings in the current list**, on by default, and the question is
    asked of only those buildings: the request's ``list`` option holds what the grid sends to
    filter its rows (``filters``, ``include_view_ids`` and ``exclude_view_ids``). SEED applies it
    to the buildings the user's access level may see, with the grid's own filtering, so the list
    can narrow what is looked at but never widen it. The counts, a report's tables and its export,
    and the follow-ups' data checks are all for the list, and the answer says so. Applying the
    answer to the grid keeps the list's filters and adds the answer's; where the grid cannot show
    both (a column filtered twice already, or buildings kept or left out by labels), the answer is
    also limited to its buildings, as for a search. The questions offered before the first one is
    asked are not narrowed by the list.

    The panel opens at the right of the grid, and its **Full screen** button makes it fill the
    inventory page in its place (the page's own header and filters stay; the grid is only hidden,
    so its filters, sorts and selection are kept). **Exit full screen**, or Escape, goes back to the
    side; applying a result to the grid also goes back, so the result is in view. The conversation,
    and whether the panel is open or full screen, are kept for the browser tab: going to a
    property's detail page and back finds them as they were left (an answer that was still coming
    is kept as far as it got, marked stopped). They are kept for the user in that organization
    only, in the tab's session storage (the latest 40 messages), never saved with the user's
    settings or sent to the server, and **Clear** forgets the conversation.

    A question that asks where the buildings are among those of their property types ("where are
    my buildings compared with national benchmarks for each property type?", "how do my buildings
    compare with ENERGY STAR benchmarks?") is answered with no model and no plan, from the same
    ENERGY STAR Data Explorer data as for one building (see above). There is a chart for each
    property type, the eight with the most buildings: the data's curve, and the user's buildings of
    that type as bars on the same scale, with a line at their median. The comparison is with every
    size, age and climate zone of the type. The sentence for each type says how many buildings it
    has, their median site EUI against the data's, and how many use more than that median. The
    buildings that are not placed are counted and said: those of a type the data has no
    distribution for (named), and those without a site EUI or a property type. It looks only at
    the buildings the user may see (and the list, if the box above is ticked). It is a starter
    question, offered when at least three buildings, and a tenth of them, have a site EUI and a
    type the data has.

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

    An inconsistencies report can be exported (*Export CSV*), to fix the values by importing the
    file again or with another tool. The file has a row for each building that has a value of a set
    written differently, among the buildings the user can see (and the report's conditions): the
    property view and property ids, the columns that identify a property in the organization's
    matching criteria and its name, the instance of each access level, the field, the value the
    building has (as stored, trailing spaces included), the value to keep, whether a change is
    needed, the set the values are in and why they were put together. The value to keep is the most
    used of the set, which is only a suggestion: change that column to keep another. The file has
    every set, not only those the report shows, up to 1,000 sets. A cell that starts with ``=``,
    ``+``, ``-`` or ``@`` is prefixed with an apostrophe so a spreadsheet does not run it as a
    formula. The export asks the model for nothing, and is not available when conditions narrow
    the report to more than 20,000 buildings.

Efficiency advice
    The building's Uniformat elements give its systems, ordered by remaining life; the TKBL gives
    their candidate measures, with no model involved; the documents and library give the evidence.
    The model ranks the candidates from those sources only, and SEED appends the catalog and the
    missing data itself.

Data isolation
--------------

* Every request checks the organization, the user's role and access level, as other v4 endpoints.
  Passages are read only through the property (and view) in the URL; no endpoint takes a passage id.
* Inventory questions read only the chosen cycle's views that the user's access level may see, narrowed, if asked, by the
  inventory list's filters and ids, which can only remove buildings from those.
* A chart of a property reads only the views of the property in the URL, in its cycles, and sends the model the question and the
  names of columns, never values.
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

The question catalog
~~~~~~~~~~~~~~~~~~~~

``backend/seed/agent/questions/`` is a reviewable map of the questions the agent can answer, and the
ones people would like it to: each question says what kind of answer it needs, what an organization
must have for it to make sense, what the agent should make of it, and which questions it leads on to.
Authors and reviewers work in YAML and a spreadsheet; nothing in the catalog is read by the agent at
run time. ``manage.py agent_questions`` checks it (``validate``), makes its draft questions from the
concepts and templates (``generate``), writes the review sheet, spreadsheet and map (``report``),
records decisions (``review``), and puts the questions to the agent's planner with a real model
(``eval --org <id>``), which CI does not run. ``seed/tests/test_agent_catalog.py`` checks the shipped
catalog and the commands without a model. Owners see it for their organization's data on the Agent
Documents page (``seed/agent/question_map.py``). The `README
<https://github.com/SEED-platform/seed/blob/develop/backend/seed/agent/questions/README.md>`_ in that
directory describes the files, the workflow and how to write a question.
