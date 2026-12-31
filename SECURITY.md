# Security: gamebook

Last reviewed: 2026-12-14 · Standards 0.1.7 · See `suite-standards/docs/security.md`

## Levels

- Sensitivity: **S1 Internal** (creative gamebook authoring content)
- Verification: **OWASP ASVS Level 1**

## Data held

| Data | Level | Where | Encrypted at rest |
|---|---|---|---|
| Series, books, nodes, prose, lore, playtests, art metadata | S1 | app database `gamebook` | disk (LUKS); backups age-encrypted |
| Uploaded artwork images and thumbnails | S1 | `/srv/suite/gamebook/data/assets/` | disk (LUKS); backups age-encrypted |
| Named admin checkpoints | S1 | `/srv/suite/gamebook/data/checkpoints/` | disk (LUKS); backups age-encrypted |
| Sessions (OIDC tokens) | S3 | `suite_sessions` | AES-256-GCM with a key from `SESSION_SECRET_FILE` |

## Threat model

Assets: authors' gamebook manuscripts and artwork, sign-in tokens, Turnstile model access.
Who might attack: someone on the internet; another signed-in suite user reading another author's
books; a malicious image or archive uploaded during import; a compromised neighbouring container.

| Threat | Mitigation |
|---|---|
| Reading or editing another person's books | `owner_sub` check on every query; foreign objects return `not_found`; tested in `tests/test_app.py` |
| Stolen session cookie | `__Host-session` cookie, HttpOnly, Secure, SameSite=Lax; tokens encrypted server-side; idle 7 d, absolute 30 d |
| Cross-site request forgery | `X-CSRF-Token` verified on every unsafe request (`AUTH-006`) |
| Malicious image / decompression bomb / zip slip | Pillow pixel/byte limits (`assets.py`), safe zip path checks (`transfer.py`), 100 MiB body limit |
| Injected script in book prose or HTML preview | strict CSP with no inline scripts; Jinja autoescaping; sandboxed template renderer for prompt templates |
| Direct cloud provider calls or leaked keys | Turnstile-only model calls (`AI-001`) using the user's `owg-models` token; redaction filter (`TEST-005`) |

## Exposure

| Port or route | Reachable from |
|---|---|
| `127.0.0.1:42005` → nginx → `https://gamebook.jpk.sh` | internet, behind SSO |
| `/health`, `/health/ready` | internet, no auth, no user data |
| `/auth/*` | internet, OIDC sign-in flow |
| `/api/v1/*` | internet, signed-in users only |

## Secrets

| Secret | File | Rotation |
|---|---|---|
| Database URL (app role) | `database_url` | yearly, or on leak |
| Database URL (migrate role) | `database_url_migrate` | yearly, or on leak |
| OIDC client secret | `oidc_client_secret` | yearly |
| Session key | `session_secret` | yearly; two lines during rotation |
| NATS credentials | `nats_creds` | yearly |

## Service credentials

None. All model calls use the signed-in person's `owg-models` access token through Turnstile.

## Not backed up

`/tmp`, `web/dist`, `web/dist-player` (rebuilt from source), `/srv/suite/gamebook/data/exports/`
(regenerable PDF, EPUB and web-player build outputs).

## Accepted scan findings

Remove a row, and its `--ignore-vuln` in the Makefile and CI workflow, once a fixed release is out.

| Finding | Package | What it is | Why it does not apply | Expires |
|---|---|---|---|---|
| CVE-2026-137940 | `pillow` 13.0.0, no fixed release yet | divide-by-minus-one crash in `PIL.ImageMath` | nothing here or in the libraries that use Pillow calls `ImageMath` | 2027-03-31 |
