# Suite app commands (docs/docker.md). `make help` lists them.
SHELL := bash
APP := gamebook
VERSION := $(shell python3 -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")
SHA := $(shell git rev-parse --short HEAD)
export APP_VERSION := $(VERSION)-$(SHA)

.PHONY: help dev test lint ci check build deploy rollback backup openapi
help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-10s %s\n", $$1, $$2}'

dev: ## run backend (:8080) and Vite (:5173) locally
	uv run uvicorn app.main:app --reload --port 8080 & cd web && npm run dev

test: ## backend and frontend tests (starts a throwaway Postgres)
	url=$$(APP=$(APP) ./scripts/test-db.sh) && TEST_DATABASE_URL=$$url uv run pytest -q
	cd web && npm test --if-present

lint: ## ruff, tsc, oxlint
	uv run ruff check . && uv run ruff format --check .
	cd web && npm run lint && npm run typecheck

openapi: ## regenerate docs/api/openapi.json and typed frontend schema
	uv run app openapi
	cd web && npx openapi-typescript ../docs/api/openapi.json --default-non-nullable false -o src/api/schema.d.ts

ci: ## the CI test, audit and conformance steps, locally: run before every push (CI-002)
	uv sync --frozen
	uv run ruff check . && uv run ruff format --check .
	url=$$(APP=$(APP) ./scripts/test-db.sh) && TEST_DATABASE_URL=$$url uv run pytest -q
	cd web && npm ci --no-audit --no-fund && npm run build && npm test --if-present
	uv run app openapi && git diff --exit-code docs/api/openapi.json
	uvx pip-audit --strict --ignore-vuln CVE-2026-137940 --disable-pip --no-deps -r <(uv export --frozen --no-dev --no-emit-project --no-emit-package suite-backend-common --no-emit-package suite-auth --no-emit-package suite-schemas)
	cd web && npm audit --omit=dev --audit-level=high
	$(MAKE) check

check: ## suite conformance (fails the deploy on any error)
	uvx --from "git+https://github.com/JPKell/galaxy-standards@conformance-v0.1.17#subdirectory=tools/conformance" suite-conformance .

build: ## build the image, tagged with version and git sha
	docker compose build app

deploy: check test build ## conformance, tests, backup, migrate, start, wait for ready
	-docker tag $(APP):current $(APP):previous
	docker compose run --rm --no-deps app app backup /backup
	docker compose up -d
	./scripts/wait-ready.sh
	docker tag $(APP):$(APP_VERSION) $(APP):current

rollback: ## go back to the previous image (the database is not rolled back; restore a backup if a migration ran)
	APP_VERSION=previous docker compose up -d --no-deps app

backup: ## one-off backup into /srv/suite/$(APP)/backup
	docker compose run --rm --no-deps app app backup /backup
