# Bayt al-Hikma backend

Add sources in the browser. A worker fetches them, a model rates each item as signal, maybe or noise, and the reader (`apps/web`) shows them next to your notes.

## Run

```bash
../../infra/install-services.sh            # both services, then http://localhost:8020
systemctl --user status hikma-api hikma-worker
journalctl --user -u hikma-worker -f       # what the worker is doing
```

Without services: `uv run hikma serve` and `uv run hikma worker` in two terminals. `uv run hikma ingest` fetches everything once, and `uv run hikma analyse` rates one batch.

Build the reader once with `pnpm install && pnpm build` in `apps/web`. Without it, `/` shows the sources page.

## Structure

```text
src/hikma/
├── domain/        entities and ports (no I/O)
├── application/   use cases and the pipeline: fetch → normalize → drop empty → drop repeats → store
├── adapters/      connectors, SQLite, vault, secrets, HTTP
├── static/        the sources page
├── bootstrap.py   the only place that joins ports and adapters
└── main.py        serve | worker | ingest | analyse
```

Imports point inwards: adapters → application → domain. A test enforces this. The API never fetches on its own schedule; it asks the worker through the database.

## Add a connector

1. Write a class in `adapters/connectors/` with the fields of the `Connector` port: a `Config` model, `uri()` and `fetch()`.
2. Add it to `CONNECTORS` in `adapters/connectors/__init__.py`.

The form in the browser is drawn from `Config`. Use `SecretStr` for passwords and tokens. Set `cost_per_item_usd` if reading costs money, and the monthly cap applies.

## Add a pipeline stage

Write a function that takes items and yields items, and put it in `STAGES` in `application/pipeline.py`.

## Ratings

Copy `.env.example` to `.env` in the repo root and add a key. The worker picks it up without a restart.

- The model gives each item a score from 0 to 10, a category, topics, a summary and a reason. 7 and above is signal, 3 and below is noise.
- It reads `vault/_system/interests.md` and your last 30 verdicts. Edit the first in the reader.
- **Private sources never go to a cloud model.** They stay unrated unless `HIKMA_LOCAL_MODEL` names an Ollama model on this machine.
- Titles you judged by hand are sent along with later ratings, except those from private sources.
- `HIKMA_AI_USD` (default 10) caps the month. Items older than 14 days are not rated.
- On a safety refusal, the API retries with another Claude model by itself (`fallbacks`).

To use another provider, write a class with the fields of the `Analyst` port and add it in `bootstrap.py`.

## Where things are stored

| What | Where |
| --- | --- |
| Sources | `vault/_system/sources/*.md`, as Qamus `Source` records |
| Interests, your verdicts | `vault/_system/interests.md`, `vault/_system/feedback.jsonl` |
| Kept items | `vault/Sources/*.md` |
| Items, ratings, run state, spending | `~/.local/share/hikma/hikma.db` |
| Passwords and tokens | `~/.local/share/hikma/secrets.json`, plain text, readable only by you |

Settings go in `~/.config/hikma.env`: `MADINA_VAULT`, `HIKMA_DATA`, `HIKMA_PAID_SOURCES_USD` (default 10).

The page has no login. It listens on this machine only and refuses requests from other websites.

## Test

```bash
uv run pytest
```
