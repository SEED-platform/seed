.PHONY: help dev stop install install-python install-backend-js install-frontend settings check-tools \
        services-up services-down run-backend run-frontend watch migrate createuser makemigrations-check \
        test test-backend test-legacy test-frontend lint \
        format typecheck build clean

# Show this list when `make` is run with no target.
.DEFAULT_GOAL := help

# Postgres/PostGIS/TimescaleDB and Redis run in Docker (see docs/source/setup_osx.rst).
COMPOSE := docker compose -f docker-compose.yml -f docker-compose.dev.yml
SEED_DB_VOLUME ?= seed_pgdata

# Django test label(s) for `make test-backend`, e.g. `make test-backend TEST=seed.tests.test_columns`.
TEST ?= seed

help: ## Show this help message.
	@echo "Usage: make [target]"
	@echo ""
	@echo "Available targets:"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z0-9_-]+:.*?## /{ printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

dev: ## Launch the Django backend and Angular frontend together (run `make services-up` first).
	./dev.sh

stop: ## Stop the running Django, Angular, and Celery dev processes (Postgres and Redis keep running).
	./stop.sh

check-tools: ## Verify uv, pnpm, and a supported Node version (24.15+ or 26+) are available.
	@command -v uv >/dev/null || { echo "uv is required (brew install uv)"; exit 1; }
	@command -v pnpm >/dev/null || { echo "pnpm is required (corepack enable)"; exit 1; }
	@node -e 'const [a, b] = process.versions.node.split(".").map(Number); if (!((a === 24 && b >= 15) || a >= 26)) { console.error("Node 24.15+ or 26+ is required, found " + process.versions.node); process.exit(1); }'

install: check-tools install-python install-backend-js install-frontend settings ## Install all dependencies and create the local settings file.

install-python: ## Install Python dependencies from the lockfile with uv.
	cd backend && uv sync --locked

install-backend-js: ## Install the backend (legacy AngularJS tooling) pnpm dependencies.
	cd backend && pnpm install --frozen-lockfile

install-frontend: ## Install the Angular app's pnpm dependencies.
	cd frontend && pnpm install --frozen-lockfile

# Never overwrites an existing settings file.
settings: ## Create backend/config/settings/local_untracked.py from the .dist template if missing.
	@if [ -f backend/config/settings/local_untracked.py ]; then \
		echo "backend/config/settings/local_untracked.py already exists"; \
	else \
		cp backend/config/settings/local_untracked.py.dist backend/config/settings/local_untracked.py; \
		echo "Created backend/config/settings/local_untracked.py; edit it for your database and Redis"; \
	fi

services-up: ## Start Postgres and Redis in Docker.
	docker volume create --name=$(SEED_DB_VOLUME) >/dev/null
	$(COMPOSE) up -d db-postgres db-redis

services-down: ## Stop the Postgres and Redis containers (data volume is kept).
	$(COMPOSE) stop db-postgres db-redis

run-backend: ## Run the Django dev server on http://localhost:8000.
	cd backend && uv run manage.py runserver

run-frontend: ## Run the Angular dev server on http://localhost:4200 (needs Django running).
	cd frontend && pnpm start

watch: ## Rebuild the Angular app on change into backend/collected_static/ng-app (served at /ng-app/).
	cd frontend && pnpm watch

migrate: ## Apply database migrations to the database configured in local_untracked.py.
	cd backend && uv run manage.py migrate

createuser: ## Create the default demo user and organization (demo@seed-platform.org / demo).
	cd backend && uv run manage.py create_default_user

makemigrations-check: ## Check that model changes have migrations.
	cd backend && uv run python manage.py makemigrations --check --dry-run --settings=config.settings.dev

test: test-backend test-legacy test-frontend ## Run all test suites (needs Postgres and Redis).

test-backend: ## Run the Django tests (TEST=<label> to narrow, e.g. seed.tests.test_columns).
	cd backend && uv run python manage.py test $(TEST) --settings=config.settings.test --parallel=auto --keepdb

test-legacy: ## Run the legacy AngularJS (Jasmine) tests.
	cd backend && pnpm test

test-frontend: ## Run the Angular test suite once (headless).
	cd frontend && pnpm test --watch=false --browsers=ChromeHeadless

# Rewrites files in place. Does not run ESLint/Stylelint; use `pnpm lint` in backend/ or frontend/ for those.
lint: ## Run all pre-commit hooks (ruff, ty, prettier, file hygiene).
	cd backend && uv run pre-commit run --all-files

# The hooks exit non-zero when they modify files, so the first pass ignores the exit code and the
# second pass confirms a clean result.
format: ## Auto-fix formatting/lint issues where possible.
	-cd backend && uv run pre-commit run ruff-check --all-files
	-cd backend && uv run pre-commit run ruff-format --all-files
	cd backend && uv run pre-commit run ruff-check --all-files
	cd backend && uv run pre-commit run ruff-format --all-files
	cd backend && pnpm lint:fix
	cd frontend && pnpm lint:fix

typecheck: ## Run ty type checking on the Python code.
	cd backend && uv run pre-commit run ty --all-files

build: ## Build the Angular app for production into backend/collected_static/ng-app.
	cd frontend && pnpm build

clean: ## Remove build artifacts and caches.
	rm -rf backend/collected_static/ng-app frontend/.angular
	rm -rf .pytest_cache .ruff_cache backend/.pytest_cache backend/.ruff_cache
	find . -type d -name "__pycache__" -not -path "*/.venv/*" -not -path "*/node_modules/*" -exec rm -rf {} +
