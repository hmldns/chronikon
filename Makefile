# chronikon — schema-driven, event-sourced work chronicle & kanban engine.
# All targets operate against this directory's compose.yaml + uv-managed venv.

.PHONY: help install up up-dev down logs logs-backend logs-frontend dashboard \
        build build-dist test test-unit test-cli test-frontend \
        shell-backend shell-frontend cli mongo \
        dev-backend dev-frontend gen-types

help:
	@printf '%s\n' \
	  "make install            install python deps via uv (creates .venv/)" \
	  "make up                 docker compose up -d  (mongo + backend + frontend)" \
	  "make up-dev             docker compose --profile dev up -d  (mongo + backend + vite dev hot-reload)" \
	  "make down               stop containers (any profile)" \
	  "make build              docker compose build (rebuilds backend + frontend images)" \
	  "make logs               tail logs from compose containers" \
	  "make logs-backend       tail only backend" \
	  "make logs-frontend      tail only frontend" \
	  "make dashboard          xdg-open http://localhost:4321" \
	  "" \
	  "make test               run full pytest suite (uses mongomock for unit tests)" \
	  "make test-unit          run unit tests only (no mongo required)" \
	  "make test-cli           run cli tests only" \
	  "make test-frontend      run frontend type-check (tsc) and Vitest suite" \
	  "" \
	  "make shell-backend      bash into the running backend container" \
	  "make shell-frontend     sh into the running frontend container" \
	  "make cli ARGS=\"...\"     run chronikon CLI on host (uv run --extra all chronikon ARGS)" \
	  "make build-dist         build sdist and wheel into dist/ via uv build" \
	  "make mongo              open mongosh against the configured KANBAN_MONGO_URL"

install:
	uv sync --extra test

up:
	@docker compose up -d mongo backend frontend
	@echo "backend (api):    http://localhost:$${KANBAN_BACKEND_PORT:-8765}"
	@echo "frontend (ui):    http://localhost:$${KANBAN_FRONTEND_PORT:-4321}"

up-dev:
	@docker compose --profile dev up -d mongo backend frontend-dev
	@echo "backend (api):    http://localhost:$${KANBAN_BACKEND_PORT:-8765}"
	@echo "frontend (dev):   http://localhost:$${KANBAN_FRONTEND_PORT:-4321}  (vite hot-reload)"

down:
	@docker compose --profile dev down

build:
	@docker compose --profile dev build

build-dist:
	uv build

logs:
	@docker compose logs -f --tail 200

logs-backend:
	@docker compose logs -f --tail 200 backend

logs-frontend:
	@docker compose logs -f --tail 200 frontend frontend-dev 2>/dev/null

dashboard:
	@xdg-open http://localhost:$${KANBAN_FRONTEND_PORT:-4321} 2>/dev/null || \
	  open http://localhost:$${KANBAN_FRONTEND_PORT:-4321}

test:
	uv run --extra test pytest -v

test-unit:
	uv run --extra test pytest -v -m "not integration"

test-cli:
	uv run --extra test pytest -v tests/test_cli*.py

test-frontend:
	cd frontend && npm run lint && npm test

shell-backend:
	@docker compose exec backend bash

shell-frontend:
	@docker compose exec frontend sh

cli:
	@uv run --extra all chronikon $(ARGS)

mongo:
	@MONGO_URL=$$( [ -f .env ] && grep -E '^KANBAN_MONGO_URL=' .env | cut -d= -f2- || echo 'mongodb://127.0.0.1:27017' ); \
	 mongosh "$$MONGO_URL"

# ─── Dev (host, no docker) ──────────────────────────────────────────────
# Runs uvicorn with --reload and the Vite dev server. Two long-running
# foreground processes — use two terminals OR run with `&` for background.

dev-backend:
	uv run --extra all uvicorn kanban_backend.main:app \
	  --host 127.0.0.1 --port $${KANBAN_BACKEND_PORT:-8765} \
	  --reload --reload-dir src

dev-frontend:
	cd frontend && npm run dev

# ─── Frontend TypeScript codegen from backend's OpenAPI ────────────────
# Dumps FastAPI's OpenAPI to frontend/src/types/openapi.json, then runs
# openapi-typescript to produce frontend/src/types/api.ts. Frontend's
# types/index.ts re-exports nice aliases over the generated types.
# Run after any change to kanban_backend response models.
gen-types:
	uv run --extra all python tools/dump_openapi.py
	cd frontend && npm run gen:types
