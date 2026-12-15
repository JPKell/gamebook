# 0016 — Adopt suite-standards 0.1.7

Date: 2026-12-14

## Context

Gamebook Studio ran as a standalone SQLite container with its own OIDC client, unversioned `/api/*`
routes, custom OKLCH CSS tokens, `lucide-react` icons, and arbitrary LLM provider configuration.
The suite now standardises every app on Python 3.13, FastAPI with `suite-backend-common` and
`suite-auth`, PostgreSQL 18 on `postgres.suite.internal:5434`, NATS JetStream transactional
outbox events, Turnstile-only model routing, hardened containers on `420xx` ports, and shared
`@jpkell/*` UI packages.

## Decision

Adopt `suite-standards` 0.1.7 while keeping every existing Gamebook feature and behaviour:

- Flatten the Python package and Alembic migrations to repo root (`app/` + `gamebook/`, `tests/`,
  `prompts/`, `web/`).
- Run the single async SQLAlchemy (`asyncpg`) engine over TLS to PostgreSQL 18, preserving all
  existing UUIDv7 primary keys in native `uuid` columns and executing the existing synchronous
  service layer inside `AsyncSession.run_sync(...)` so domain mutations and `suite_outbox` writes
  share one transaction.
- Replace custom OIDC/session code with `suite-auth` (`__Host-session`, CSRF header, `AUTH-010`
  quiet sign-in) and key user ownership on `owner_sub`.
- Route all live LLM calls exclusively through Turnstile (`SUITE_API_URL`) with the signed-in
  person's `owg-models` token and `X-Suite-Sensitivity: s1`; keep the built-in `offline` fake model
  for tests and store default role prompts in `prompts/*.md`.
- Replace SQLite-file checkpoints with gzipped domain-table snapshots + asset hash manifests under
  `DATA_DIR/checkpoints/`.
- Migrate the frontend onto `@jpkell/tokens`, `@jpkell/icons`, `@jpkell/auth-client` and
  `@jpkell/ui` while keeping React Flow, CodeMirror 6 and the standalone offline web player.
- Keep strict `script-src 'self'` and per-request nonce `style-src-elem 'self' 'nonce-...'`
  (`style_nonce=True` with `EditorView.cspNonce` for CodeMirror 6 and nonce-forwarded `srcDoc`
  print previews), adding only `style-src-attr 'unsafe-inline'` (React Flow node transforms and
  chart bar widths) and `frame-src 'self' blob:` (print/sample PDF previews). Verified with 0
  CSP violations across all 16 Studio views in headless Chromium.

## Consequences

- Gamebook conforms to `suite-standards` 0.1.7, gains encrypted nightly backups and off-site
  restore drills, shares SSO and theming with the rest of the suite, and stops exposing arbitrary
  provider URLs or API keys.
- Weight Room's OIDC client adds `https://gamebook.jpk.sh/auth/callback` alongside the legacy
  `/api/auth/callback` during switchover; nginx switches from `127.0.0.1:8788` to `127.0.0.1:42005`.
