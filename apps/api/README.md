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
└── main.py        serve | worker | ingest | analyse | index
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

- The model gives each item a score from 0 to 10, a category, topics, a summary, a reason, and the names and facts for the graph. 7 and above is signal, 3 and below is noise.
- It reads `vault/_system/interests.md` and your last 30 verdicts. Edit the first in the reader.
- **Private sources never go to a cloud model.** They stay unrated unless `HIKMA_LOCAL_MODEL` names an Ollama model on this machine.
- Titles you judged by hand are sent along with later ratings, except those from private sources.
- `HIKMA_AI_USD` (default 10) caps the month. Items older than 14 days are not rated.
- On a safety refusal, the API retries with another Claude model by itself (`fallbacks`).

To use another provider, write a class with the fields of the `Analyst` port and add it in `bootstrap.py`.

## Search, similarity and graph

The worker turns every item and every note into vectors, on this machine. Private texts are included, because nothing leaves it. The models (about 2.5 GB) are downloaded once from Hugging Face.

| Part | How |
| --- | --- |
| Text | `paraphrase-multilingual-mpnet-base-v2`, about 50 languages, in passages of up to 1200 characters |
| Pictures | `siglip2-base-patch16-224`, found by describing them, or by another picture |
| Search | Words (SQLite FTS5) and meaning, joined by reciprocal rank |
| Related | Nearest documents; above 0.85 they are "probably the same story" |
| Guess | For unrated items: what you said about the most similar ones. Needs three of them |
| Graph | Computed on request from sources, topics, names, facts, links, `[[wikilinks]]` and similarity |

Every result has a `source_name`, a `link` that opens it here, and the `url` of the original if there is one. Every graph edge lists the documents that prove it.

- Names and facts come from the rating model, so they need a key. Topics also come from tag links in the articles, without a model.
- Pictures are loaded only for items of public sources, since loading one tells its server that you read it. Pictures stored in the vault are included. Addresses in the home network are refused.
- The limits in `application/search.py` were measured on 34 texts with 21 questions in English, German and Arabic (19 right at first place). Measure again when you change the model.

## Where things are stored

| What | Where |
| --- | --- |
| Sources | `vault/_system/sources/*.md`, as Qamus `Source` records |
| Interests, your verdicts | `vault/_system/interests.md`, `vault/_system/feedback.jsonl` |
| Kept items | `vault/Sources/*.md` |
| Words, vectors, small pictures, models | `~/.local/share/hikma/index.db`, `images/`, `models/`. Delete them and the worker builds them again |
| Items, ratings, run state, spending | `~/.local/share/hikma/hikma.db` |
| Passwords and tokens | `~/.local/share/hikma/secrets.json`, plain text, readable only by you |

Settings go in `~/.config/hikma.env`: `MADINA_VAULT`, `HIKMA_DATA`, `HIKMA_PAID_SOURCES_USD` (default 10).

The page has no login. It listens on this machine only and refuses requests from other websites.

## Test

```bash
uv run pytest
```

## Sources from Dhakira

Bayt al-Hikma opens the Obsidian vaults that Dhakira knows (its sources, also those on a brain disk). In the page: **Sources from Dhakira**.

- **Mount** a source to read it here. Which ones are mounted is kept in `$HIKMA_DATA/shelves.json`; the vaults themselves are not copied.
- **New note** writes into the chosen source, in a folder (`Inbox` by default), named after its title. It goes in raw, with `status: raw` and `version: 1`, and Dhakira indexes it on its next run (on the GPU worker when it is there).
- **Saving** counts `version` up and keeps the text before in `<source>/.history/<note>/v<n>.md`. Dhakira and Obsidian both skip dot folders, and the history travels with the brain. A note changed elsewhere since it was opened is not overwritten (409).
- **Tags** are the frontmatter `tags` plus the `#tags` in the text. Links are `[[wiki links]]`, resolved by file name, first in the note's own source.
- **Graph**: one source, several together (a link may cross into another source), or only what they share (the same note name, tags, link targets). Notes without links are hidden unless asked for.
- **Statistics** per source: notes, words, links, broken links, notes alone, tags, raw notes waiting, and Dhakira's chunks, vectors and time of indexing.
- **Open in Obsidian** uses an `obsidian://` link; a path in `/mnt/<drive>/` is given as Windows names it.
- **A note** is shown three ways: *Edit* (live preview, as in Obsidian), *Read* (the same page, nothing changes by a click) and *Raw* (the Markdown as written). Pictures, PDFs, sound and film it embeds, `![[name]]` or `![alt](path)`, are drawn under their line.
- **Editor** (in the sidebar, above Search): choose the source and folder, then write a **note** (title, tags, a formatting bar for headings, emphasis, lists, tasks, quotes, `[[links]]`, callouts, tables, code, math, and pictures of the source or brought in), make a **text file** (CSV, JSON, a script...), or **bring in files** by dropping them. A note not created yet is kept in the browser. The editor stays on CodeMirror, which leaves Markdown as it is written: editors that rebuild it from a tree (Milkdown, MDXEditor) turn `[[links]]` into `\[\[links]]` and break callouts.
- **Every other file** of a source is listed under its notes, "Pictures and documents", and shown in the page: pictures, PDF (the browser's own viewer), sound, film, Word (`docx-preview`), Excel (`read-excel-file`), CSV and TSV as tables, text and code. A web page is shown in a sandbox. Slides and other kinds can be downloaded; where Dhakira read a document into a note, that note is one click away.
- Files are sent as they are by `GET /api/shelves/{name}/file?path=`, only those of a mounted source, never through a link or a hidden folder. Everything but a PDF comes with `Content-Security-Policy: sandbox`, so nothing in a vault can run as this page.

API: `GET /api/shelves`, `PUT /api/shelves/{name}/mount {on}`, `GET|POST /api/shelves/{name}/notes`, `GET|PUT /api/shelves/{name}/note`, `GET /api/shelves/{name}/note/versions/{n}?path=`, `GET /api/shelves/{name}/files`, `POST /api/shelves/{name}/files?file_name=&folder=` (the body is the file, at most 50 MB), `GET /api/shelves/{name}/file?path=&download=`, `GET /api/shelves/graph?sources=a,b&mode=union|intersection&tags=`, `GET /api/shelves/stats`. Dhakira's address: `HIKMA_DHAKIRA` (default `http://127.0.0.1:8080`).
