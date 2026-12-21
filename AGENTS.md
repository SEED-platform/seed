# SEED Platform Agent Guide

SEED manages organization-scoped building and tax-lot inventories, imports,
meter readings, and energy analyses. Its Django/DRF backend uses PostgreSQL with
PostGIS/TimescaleDB and Celery/Redis; two frontends share the backend and APIs.

This file applies to the SEED repository. Nested guides add area-specific
instructions; read the relevant guides below before working in those areas,
even when starting a session at the repository root. Treat configuration files
and executable code as the source of truth when older documentation disagrees.
Paths and commands in these guides are relative to the repository root unless
explicitly noted otherwise.

## Start Here

- Run `git status --short --branch` before editing. Preserve existing changes;
  do not switch branches or reset files implicitly.
- Read the nearest implementation and its tests before changing behavior. Use
  the map below to avoid searching the entire repository unnecessarily.
- Check `backend/.python-version`, `backend/pyproject.toml`, `backend/uv.lock`,
  and the `package.json` files in `backend/` and `frontend/` for toolchain and
  dependency versions; do not infer them from an older README.
- Never commit or print credentials from `.env`, `local_untracked.py`, API test
  user files, or service configuration. Use the checked-in `.dist` for examples.
- Confirm database targets before running migrations. Obtain explicit approval
  for destructive commands (flush, reset, drop, restore) or changes to shared or
  production databases; ordinary tests should use disposable test databases.

## Layout, Scoped Guides, and Entry Points

The repository root holds what spans both projects: CI (`.github/`), Docker and
Compose files, `docker/`, `docs/`, and shared formatting configuration.

| Area                 | Guide and entry points                                                                                                                                                                                                                                 |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Django backend       | [backend/AGENTS.md](backend/AGENTS.md): the Django project root (`manage.py`, `config/`, `seed/`, `ng_seed/`), with the API/model/import map, backend invariants, tests, and migrations.                                                               |
| Legacy frontend      | [backend/seed/static/seed/AGENTS.md](backend/seed/static/seed/AGENTS.md): AngularJS routes, controllers, services, and tests. Also read it for `backend/seed/templates/` and `backend/seed/landing/static/`.                                           |
| Containers and proxy | [docker/AGENTS.md](docker/AGENTS.md): builds, startup, static assets, and nginx. Also read it for root `Dockerfile*`, `docker-compose*.yml`, CI image builds in `.github/workflows/`, and compression settings in `backend/config/settings/common.py`. |
| New Angular frontend | [frontend/AGENTS.md](frontend/AGENTS.md): the Angular app, with its architecture, conventions, and commands. Also read `frontend/DEVELOPER.md` before editing.                                                                                         |

The links above explicitly cover related work outside each guide's directory;
a nested file alone does not govern sibling or parent directories. Keep shared
rules here and specialized guidance in the relevant guide, without duplication.

## Setup and Local Commands

Use `uv` for Python and the pnpm version declared by each project's
`package.json`.

```sh
cd backend
uv sync --locked
pnpm install --frozen-lockfile
cd ../frontend
pnpm install --frozen-lockfile
```

- Both dev and test settings require `backend/config/settings/local_untracked.py`.
  If missing, create it from `backend/config/settings/local_untracked.py.dist` and
  configure the local services. Never overwrite an existing local configuration.
- Django needs PostgreSQL/PostGIS and native GDAL/GEOS libraries. SQLite is not
  a substitute for this application's tests. See
  [local setup](docs/source/setup_osx.rst) and
  [Docker setup](docs/source/setup_docker.rst). For native Windows development,
  GDAL/GEOS must be discoverable through the environment or the library-path
  settings; Python dependencies alone do not provide these native libraries.
- Redis supports caching and Celery. Basic local development can use eager
  Celery tasks as described in [README.md](README.md); asynchronous API workflows
  require a real worker. Local settings can override the test defaults too.
- `backend/` and `frontend/` are independent pnpm projects, each with its own
  `pnpm-workspace.yaml` and lockfile. The backend workspace (legacy AngularJS
  tooling plus `vendors/`) keeps a separate lockfile per package. Install and
  update dependencies in the project that owns them.

After configuring services and initializing a confirmed local database using
the setup docs, start the development server from `backend/`:

```sh
uv run python manage.py runserver --settings=config.settings.dev
```

## Tests and Quality Checks

Prefer a focused test first, then broaden coverage for shared behavior. The
backend, legacy frontend, and Angular guides contain their test commands and
service requirements.

```sh
cd backend
uv run pre-commit run --files path/to/changed_file.py
uv run pre-commit run --all-files
uv run pre-commit run ty --all-files
pnpm lint
```

- Pre-commit runs Ruff and ty. Use the hook to get the pinned type checker. Local
  Prettier hooks need `backend/node_modules` installed. `pnpm lint` in `backend/`
  additionally runs ESLint/Stylelint and template formatting checks; a passing
  pre-commit run does not replace it for frontend changes. The Angular app has
  its own `pnpm lint` in `frontend/`.
- `--all-files` covers tracked files; explicitly pass new, untracked files too.
  Review formatter changes and rerun hooks until clean. Fix real issues before
  adding suppressions; keep unavoidable framework exceptions narrow and explained.
- CI's relevant quality environments are `uv run tox -e precommit` and
  `uv run tox -e lint`, run from `backend/`, and the `frontend` job (Angular
  lint, tests, and build). Consult `backend/tox.ini` and
  `.github/workflows/ci.yml` before running other environments. Standalone
  management commands such as `flush_db` operate on the configured database;
  selecting test settings alone does not switch them to a test database.

## Two Frontends and Migration Boundaries

- The **legacy AngularJS app** serves `/app/` from `backend/seed/static/seed/`.
- The **new Angular app** serves `/ng-app/` and lives in `frontend/`. Its build
  writes to `backend/collected_static/ng-app`, which Django serves in
  development.
- Both UIs are live, and the Angular app is the default. `/` opens it unless the
  browser switched to the legacy UI with the link in the Angular app, which
  `backend/seed/landing/ui_preference.py` remembers in a cookie. Links to `/app/`
  still open AngularJS, so do not assume implementing an Angular page redirects
  users away from it. Do not remove or change legacy behavior during a migration
  unless explicitly requested. Shared API changes may affect both clients.
- A change that spans the backend API and the Angular app belongs in one pull
  request, so both sides are reviewed and tested together.

## Dependency Changes

Review upstream changelogs/migration notes and actual usage. Update
`backend/pyproject.toml` and `backend/uv.lock` together, e.g.
`uv lock --upgrade-package <package>`, then `uv sync --locked` and
`uv lock --check`. Do not bypass transitive constraints silently; document any
tested override and when it can be removed.

Maps in both UIs use OpenLayers (`ol`); do not add another mapping package. The
default mapping configuration (projections, base maps, default view and zoom,
tile hosts) is defined in the Angular guide,
[frontend/AGENTS.md](frontend/AGENTS.md#maps-openlayers).

## Conventions and Git Workflow

- Let `backend/ruff.toml`, `backend/ty.toml`, `.pre-commit-config.yaml`, and the
  frontend configs define formatting/checks. Prefer existing local helpers over
  new abstractions.
- New project Python files start with this header (historical migrations are not
  a reason to add unrelated header churn):

```python
"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""
```

- SEED's integration/default branch is `develop`; do not assume `main` is the
  base. When asked to create a branch/PR, confirm with
  `gh repo view SEED-platform/seed --json defaultBranchRef`, fetch the intended
  base, and branch from up-to-date `origin/develop`, preserving current work.
  Verify the PR base and diff after creation.
- Keep fixes scoped; avoid generated assets, lockfile churn, migrations, or
  unrelated refactors unless required by the task. Report commands actually run,
  results, and anything unverified or blocked, including missing service credentials.

Further reference: [README.md](README.md),
[developer resources](docs/source/developer_resources.rst), and
[container notes](docker/README.md). Keep this guide focused on durable entry
points and pitfalls rather than duplicating those manuals or dependency versions.
