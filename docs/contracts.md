# Contracts: Gamebook Studio

See `suite-standards/docs/events.md`.

## Events sent

| Subject | When | `data` |
|---|---|---|
| `suite.gamebook.series.created` | a series is created or imported | none |
| `suite.gamebook.series.updated` | a series is updated | none |
| `suite.gamebook.series.deleted` | a series is deleted | none |
| `suite.gamebook.book.created` | a book is created | none |
| `suite.gamebook.book.updated` | a book is updated | none |
| `suite.gamebook.book.deleted` | a book is deleted | none |
| `suite.gamebook.book.exported` | a PDF, EPUB or web-player export finishes | `{"format": "pdf" \| "epub" \| "web_player"}` |

Sensitivity: `s1`. Events carry `{type, id, version}` in `subject`; readers fetch full details
through `/api/v1/*` with the signed-in person's token.

## Events read

None.

## Shared objects owned

None of the starting cross-app shared objects (`topic`, `source`, `note`, `episode`, `transcript`,
`task`).

## Tools (MCP)

None.
