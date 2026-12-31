.PHONY: help dev dev-agent stop install install-python install-backend-js install-frontend settings check-tools \
        services-up services-down llm llm-models llm-stop llm-status \
        run-backend run-frontend watch migrate createuser makemigrations-check \
        test test-backend test-legacy test-frontend lint \
        format typecheck build clean

# Show this list when `make` is run with no target.
.DEFAULT_GOAL := help

# Postgres/PostGIS/TimescaleDB and Redis run in Docker (see docs/source/setup_osx.rst).
COMPOSE := docker compose -f docker-compose.yml -f docker-compose.dev.yml
SEED_DB_VOLUME ?= seed_pgdata

# Django test label(s) for `make test-backend`, e.g. `make test-backend TEST=seed.tests.test_columns`.
TEST ?= seed

# Local model server for the in-app SEED Agent (docs/source/agent.rst). Uses the LM Studio CLI (`lms`), like the Confluence project.
# AGENT_*_MODEL is what `lms get` downloads; AGENT_*_KEY is the id the model is loaded as and the agent asks for.
# Any variable can be set on the command line to use another chat model, e.g. AGENT_LLM_MODEL=... AGENT_LLM_KEY=...
# (and AGENT_REASONING_EFFORT=none for a reasoning model that should not spend its token budget thinking; the default,
# Granite 4.2, ignores it in LM Studio and is kept brief by SEED itself, see docs/source/agent.rst).
# The default chat model is an MLX build, which runs on Apple silicon only. Elsewhere (Linux, Windows, Intel Macs), set
# AGENT_LLM_MODEL and AGENT_LLM_KEY to a GGUF build that `lms ls`/LM Studio's search lists, or run any OpenAI-compatible
# server (Ollama, llama.cpp, vLLM) and point SEED_AGENT_LLM_URL at it (docs/source/agent.rst).
LMS ?= lms
AGENT_LLM_MODEL ?= lmstudio-community/granite-4.2-8b-MLX-4bit
AGENT_LLM_KEY ?= granite-4.2-8b-mlx
AGENT_EMBED_MODEL ?= nomic-ai/nomic-embed-text-v1.5-GGUF
AGENT_EMBED_KEY ?= text-embedding-nomic-embed-text-v1.5
AGENT_CONTEXT_LENGTH ?= 16384
AGENT_REASONING_EFFORT ?=

help: ## Show this help message.
	@echo "Usage: make [target]"
	@echo ""
	@echo "Available targets:"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z0-9_-]+:.*?## /{ printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

dev: ## Launch the Django backend and Angular frontend together (run `make services-up` first).
	./dev.sh

dev-agent: ## Like `make dev`, with the SEED Agent enabled against the models that `make llm` loads.
	SEED_AGENT_ENABLED=true SEED_AGENT_CHAT_MODEL=$(AGENT_LLM_KEY) SEED_AGENT_EMBED_MODEL=$(AGENT_EMBED_KEY) \
		SEED_AGENT_REASONING_EFFORT=$(AGENT_REASONING_EFFORT) ./dev.sh

stop: ## Stop the running Django, Angular, and Celery dev processes (Postgres and Redis keep running).
	./stop.sh

llm-models: ## Download the SEED Agent's chat and embedding models with the LM Studio CLI (skips ones already downloaded).
	@command -v $(LMS) >/dev/null || { echo "lms not found: open LM Studio once, then run ~/.lmstudio/bin/lms bootstrap"; exit 1; }
	@case "$(AGENT_LLM_MODEL)" in *MLX*) [ "$$(uname -s)-$$(uname -m)" = "Darwin-arm64" ] || { \
		echo "$(AGENT_LLM_MODEL) is an MLX build for Apple silicon: set AGENT_LLM_MODEL and AGENT_LLM_KEY to a GGUF build"; exit 1; };; esac
	@have="$$($(LMS) ls --json)" || exit 1; \
	for m in $(AGENT_EMBED_MODEL) $(AGENT_LLM_MODEL); do \
		if printf '%s' "$$have" | grep -qF "$$m"; then echo "already downloaded: $$m"; \
		else $(LMS) get "$$m" -y || exit 1; fi; \
	done

llm: ## Start the LM Studio server (127.0.0.1 only) and load the SEED Agent's chat and embedding models.
	@command -v $(LMS) >/dev/null || { echo "lms not found: open LM Studio once, then run ~/.lmstudio/bin/lms bootstrap"; exit 1; }
	$(LMS) server start --bind 127.0.0.1
	@loaded="$$($(LMS) ps --json)" || exit 1; \
	if printf '%s' "$$loaded" | grep -qF '"identifier":"$(AGENT_LLM_KEY)"'; then echo "already loaded: $(AGENT_LLM_KEY)"; \
	else $(LMS) load $(AGENT_LLM_KEY) --identifier $(AGENT_LLM_KEY) --context-length $(AGENT_CONTEXT_LENGTH) -y || exit 1; fi; \
	if printf '%s' "$$loaded" | grep -qF '"identifier":"$(AGENT_EMBED_KEY)"'; then echo "already loaded: $(AGENT_EMBED_KEY)"; \
	else $(LMS) load $(AGENT_EMBED_KEY) --identifier $(AGENT_EMBED_KEY) -y || exit 1; fi
	@echo "Ready. Start SEED with the agent enabled: make dev-agent"

llm-status: ## Show the models LM Studio has loaded.
	@$(LMS) server status
	@$(LMS) ps

llm-stop: ## Unload the SEED Agent's chat model to free memory (the LM Studio server and other loaded models keep running).
	-$(LMS) unload $(AGENT_LLM_KEY)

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
