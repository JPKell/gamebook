# Agent rules for gamebook

## Commands

- `make test`: all tests (starts a throwaway Postgres 18). Run before every commit.
- `make lint`: ruff, oxlint and TypeScript.
- `make ci`: runs every CI step locally. Run before every push.
- `make check`: suite conformance. Must pass before deploy.
- `make openapi`: regenerate `docs/api/openapi.json` and `web/src/api/schema.d.ts`.
- `uv run alembic revision --autogenerate -m "<change>"`: new migration. Review it by hand.

## Layout

- `app/`: suite entrypoint (`main.py`, `settings.py`, `models.py`, `events.py`, `cli.py`, `move_v1.py`, `migrations/`).
- `gamebook/`: pure core engine (`core/` — no IO or DB imports, enforced by `tests/test_architecture.py`), ORM models (`db/`), services (`services/`), schemas (`schemas/`), renderers (`render/`), exporters (`export/`), job runner (`jobs/`), Turnstile client (`llm/`), and `/api/v1` routers (`api/routers/`).
- `prompts/`: built-in model prompts with front matter. Bump `version` when changing a prompt.
- `web/`: React 19 + Vite + Tailwind 4 studio SPA and standalone offline web player (`dist-player`).
- `tests/`: pytest suite running against a throwaway Postgres 18.

## Rules

- All routes need sign-in except `/health*` and `/auth/*`. Use `CurrentUser` (or `AdminUser`) on every route.
- Check `owner_sub` on every read and write. Return `NotFound` for objects the person cannot see.
- Raise `SuiteError` subclasses for errors; never return `{"detail": ...}`.
- Write outbox events in the same transaction as the change (`record_event`).
- Route all model calls through Turnstile (`SUITE_API_URL`) with the person's token and `X-Suite-Sensitivity: s1`.
- No colours, sizes or fonts in app code; `@jpkell/tokens`, `@jpkell/icons`, and `@jpkell/ui` only.
- No secrets in code, `.env`, logs or tests.
- Do not copy code from suite-standards; install it.

## Suite standards

This app follows suite-standards (`~/repos/galaxy-standards`, or
`https://github.com/JPKell/galaxy-standards`). The version it meets is in `standards.lock`.
Before changing structure, styling, auth, logging, Docker or docs,
read the matching file in suite-standards/docs/.

**Stay current.** Before other work in this app, compare `standards.lock` with the current version
in suite-standards' `STANDARDS.md` (`git -C ~/repos/galaxy-standards pull` first). If this app is
behind, update it first, in its own commit. `make check` also warns when it is behind.

To update to a new standards version:
1. Read suite-standards/CHANGELOG.md from the locked version to the newest.
2. Apply each version's migration notes in order, oldest first.
3. Bump every shared package to the version in suite-standards' `STANDARDS.md` package table:
   `@jpkell/*` in `web/package.json`; the `*-v` tags in `pyproject.toml` (`[tool.uv.sources]` and
   `[tool.uv] override-dependencies`).
4. Refresh the lockfiles: `NODE_AUTH_TOKEN=$(gh auth token) npm install` in `web/`, `uv lock`.
5. Point `Makefile` and `.github/workflows/ci.yml` at the newest `conformance-v` tag; set the
   standards version in `app/cli.py` (`STANDARDS`) and `Dockerfile` (`suite.standards`).
6. Update `standards.lock`: `standards`, every `[packages]` version, and `checked` (today).
7. Run `make ci` and fix every failure, including conformance warnings.
8. Commit, push, and deploy by this app's own deployment method.
9. After deploying, check that `/health/ready` reports the new version in `standards`.

`standards.lock` is the one source of this app's standards version. `/health/ready` reads it from
`/srv/standards.lock`, so keep `COPY standards.lock /srv/standards.lock` in the `Dockerfile`; `unknown`
means it is missing. `STANDARDS` in `app/cli.py` and the `suite.standards` label must match it
(`make check`, HEALTH-005). Never hard-code the version anywhere else.
