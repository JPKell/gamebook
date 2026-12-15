# Gamebook Studio

Gamebook Studio is an authoring, simulation and publishing studio for choose-your-own-adventure RPG
gamebooks. Write branching stories with a visual graph and rules language, playtest with bots or
LLMs through Turnstile, and export print PDFs, EPUBs and an offline web player.

![Gamebook Studio](docs/screenshot.png)

## Run it locally

Needs Python 3.13 with uv, Node 24, WeasyPrint system libraries (`pango`, `cairo`, `gdk-pixbuf`),
and access to PostgreSQL 18 (or Docker for the throwaway test DB).

```sh
cp .env.example .env               # put secret files in ./secrets (mode 600)
uv sync
cd web && NODE_AUTH_TOKEN="$(gh auth token)" npm ci && cd ..
uv run app migrate
make dev                            # backend on :8080, web on http://localhost:5173
```

`NODE_AUTH_TOKEN` (a GitHub token with `read:packages`) must be set to install `@jpkell/*`.

## Configure it

Every variable is listed in [.env.example](.env.example) and explained in
`suite-standards/docs/config.md`. Secrets are files (`*_FILE`), never plain variables.

## Deploy it

```sh
make deploy      # conformance, tests, backup, migrate, start, wait for /health/ready
make rollback    # previous image; restore a backup if a migration ran
```

## Backups and restore

The host's nightly `suite-backup` job runs `app backup`. To restore:
`docker compose run --rm --no-deps app app restore /backup/<stamp>`. See [SECURITY.md](SECURITY.md)
for what is not backed up.

## Docs

- [AGENTS.md](AGENTS.md): rules for agents and people working here
- [SECURITY.md](SECURITY.md): sensitivity, threats, exposure, secrets
- [docs/contracts.md](docs/contracts.md): events and shared objects
- [docs/api/openapi.json](docs/api/openapi.json): the OpenAPI schema
- [docs/adr/](docs/adr/): architecture decision records
- [docs/SPEC.md](docs/SPEC.md): product specification

## Owner

Jordan Kell
