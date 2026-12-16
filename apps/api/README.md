# Bayt al-Hikma backend

Add sources in the browser; a worker fetches them into one list of Items.

## Run

```bash
../../infra/install-services.sh            # both services, then http://localhost:8020
systemctl --user status hikma-api hikma-worker
journalctl --user -u hikma-worker -f       # what the worker is doing
```

Without services: `uv run hikma serve` and `uv run hikma worker` in two terminals. `uv run hikma ingest` fetches everything once.

## Structure

```text
src/hikma/
├── domain/        entities and ports (no I/O)
├── application/   use cases and the pipeline: fetch → normalize → drop empty → drop repeats → store
├── adapters/      connectors, SQLite, vault, secrets, HTTP
├── static/        the page
├── bootstrap.py   the only place that joins ports and adapters
└── main.py        serve | worker | ingest
```

Imports point inwards: adapters → application → domain. A test enforces this. The API never fetches on its own schedule; it asks the worker through the database.

## Add a connector

1. Write a class in `adapters/connectors/` with the fields of the `Connector` port: a `Config` model, `uri()` and `fetch()`.
2. Add it to `CONNECTORS` in `adapters/connectors/__init__.py`.

The form in the browser is drawn from `Config`. Use `SecretStr` for passwords and tokens. Set `cost_per_item_usd` if reading costs money, and the monthly cap applies.

## Add a pipeline stage

Write a function that takes items and yields items, and put it in `STAGES` in `application/pipeline.py`.

## Where things are stored

| What | Where |
| --- | --- |
| Sources | `vault/_system/sources/*.md`, as Qamus `Source` records |
| Items, run state, spending | `~/.local/share/hikma/hikma.db` |
| Passwords and tokens | `~/.local/share/hikma/secrets.json`, plain text, readable only by you |

Settings go in `~/.config/hikma.env`: `MADINA_VAULT`, `HIKMA_DATA`, `HIKMA_PAID_SOURCES_USD` (default 10).

The page has no login. It listens on this machine only and refuses requests from other websites.

## Test

```bash
uv run pytest
```
