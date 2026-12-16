# Bayt al-Hikma · بيت الحكمة

> **The House of Wisdom.** A local-first command center that brings Signal, X, RSS and Obsidian into one calm dashboard and writes what matters back into your vault.

**Status:** early development (Phase 1: Foundation). Expect breaking changes.

---

## The name

**Bayt al-Hikma** (Arabic: بيت الحكمة) means **"The House of Wisdom"**.

- **Bayt** (بيت) means *house* or *home*.
- **al-Hikma** (الحكمة) means *the wisdom*: knowledge that has been understood and can guide action.

The original House of Wisdom was a library, translation center and academy in **Baghdad**, at its height under the Abbasid caliphs Harun al-Rashid and al-Ma'mun (late 8th to 9th century). Scholars there collected manuscripts from Greek, Persian, Indian and Syriac traditions, translated them into Arabic, discussed them, and built on them. Work associated with this period shaped algebra (al-Khwarizmi, whose name gave us the word *algorithm*), astronomy, medicine and philosophy, and much of it later reached Europe.

This project borrows that idea on a personal scale:

| House of Wisdom | This project |
| --- | --- |
| Manuscripts gathered from many lands | Messages, posts and articles gathered from many sources |
| Translators turning them into one language | Agents turning raw streams into clear Markdown notes |
| Scholars debating in the *majlis* | You and your cofounder deciding in Signal, captured as a digest |
| A library that grows and is built upon | An Obsidian vault that grows and becomes context for the next question |

The goal is not more information. It is **hikma**: knowledge you understand well enough to act on.

---

## Why

Knowledge is spread across chat groups, social feeds, newsletters and notes. Bayt al-Hikma pulls those streams together, ranks them against what you care about, and turns them into:

- a **daily brief** of the most relevant AI, dev and project updates
- a **cofounder digest** of decisions, open questions and to-dos from Signal groups
- **evergreen topic notes** that grow over time
- a **Notion-style workspace** over your Obsidian vault

Your Obsidian vault is the source of truth. Every AI output is a plain Markdown note with frontmatter, so nothing is locked inside the app.

## What works today

Sources (feeds, newsletters by IMAP, folders, X Lists), a worker that fetches them, ratings by a model, a reader with an Obsidian-style editor over your vault, search by word, meaning and picture in many languages, and a knowledge graph. It needs Python, uv, Node and pnpm, but no Docker. Run it with `make` in [Madinat al-Salam](https://github.com/mralioo/Madinat-al-Salam), and see [apps/api](apps/api/README.md) for details. The rest of this page describes the full design, including parts that are not built yet.

## Features

| Area | What it does | Status |
| --- | --- | --- |
| Vault sync | Watches the Obsidian vault, indexes notes into Chroma | Phase 1 |
| Signal ingest | Reads selected groups through `signal-cli` (JSON-RPC daemon) | Phase 1 |
| Feed ingest | RSS, RSSHub, Hacker News (`hnrss`), arXiv, GitHub releases | Phase 1 |
| Daily brief | Ranked, clustered summary written to `Daily/YYYY-MM-DD Brief.md` | Phase 1 |
| Dashboard | Today, Feed, Topics and Ask views (Tauri + React) | Phase 2 |
| Agents | OpenWorker Harness SDK in app, Hermes Agent for schedules and chat | Phase 3 |
| X ingest | Lists and bookmarks via the pay-per-use X API, with a budget cap | Phase 3 |
| Notion layer | BlockNote editor, table, board and calendar views over frontmatter | Phase 4 |
| Facebook groups | Manual clipping only (Meta has no Groups API since 2024) | Later |

## Architecture

```mermaid
flowchart TD
    subgraph Sources
        S1[Signal groups]
        S2[X lists and bookmarks]
        S3[RSS / HN / arXiv]
        S4[Facebook clips]
        S5[Obsidian vault]
    end

    subgraph Ingestion
        I1[signal-cli daemon]
        I2[X API client]
        I3[Feed poller + RSSHub]
        I4[Web clipper]
        I5[File watcher]
    end

    subgraph Core
        Q[(Redis job queue)]
        PG[(Postgres)]
        CH[(Chroma)]
        R[LiteLLM model router]
    end

    subgraph Agents["Agents (shared MCP tools)"]
        A1[Triage - local model]
        A2[Daily brief]
        A3[Topic curator]
        A4[Signal digest]
        A5[Research]
    end

    subgraph Outputs
        O1[Desktop app]
        O2[Chat via Hermes]
        O3[Obsidian vault]
    end

    S1 --> I1
    S2 --> I2
    S3 --> I3
    S4 --> I4
    S5 --> I5
    I1 & I2 & I3 & I4 & I5 --> Q --> PG & CH
    PG & CH & R --> A1 & A2 & A3 & A4 & A5
    A1 & A2 & A3 & A4 & A5 --> O1 & O2 & O3
    O3 -. re-indexed .-> I5
```

Ingestion is plain code with retries and rate limits. Only the agent layer spends LLM tokens. The model router sends private Signal content to local models by default and uses frontier APIs for synthesis.

## Tech stack

| Layer | Choice |
| --- | --- |
| Desktop shell | Tauri 2 (Rust) |
| Frontend | React, Vite, TypeScript, Tailwind, shadcn/ui, TanStack Query |
| Editor | BlockNote (Markdown import and export) |
| Agents (in app) | OpenWorker Harness SDK (`@openworkerai/harness-sdk`) |
| Agents (always on) | Hermes Agent (Nous Research): cron, memory, Signal and Telegram chat |
| Tools | MCP servers for vault, items, search, feeds, Signal, tasks |
| Models | LiteLLM proxy: Anthropic, OpenAI, Gemini, OpenRouter, Ollama, vLLM |
| API | FastAPI (Python) |
| Jobs | Redis + Arq |
| Database | Postgres (SQLite for local dev) |
| Vector store | Chroma (self-hosted), behind a `Retriever` interface |
| Ingestion | signal-cli, RSSHub, hnrss, X API |
| Observability | Langfuse (self-hosted) |

## Repository layout

```text
bayt-al-hikma/
├── apps/
│   ├── desktop/          # Tauri + React dashboard
│   └── api/              # FastAPI backend
├── packages/
│   ├── agents/           # OpenWorker agents, prompts, skills
│   ├── mcp-servers/      # vault, items, search, feeds, signal, tasks
│   ├── ingest/           # source connectors (signal, x, rss, clipper)
│   └── retriever/        # Chroma wrapper, swappable backend
├── vault-template/       # starter folders and _system/ prompts
├── infra/
│   └── docker-compose.yml
├── docs/
│   └── architecture.md
└── .env.example
```

## Getting started

### Prerequisites

- Docker and Docker Compose
- Node.js 20+ and pnpm
- Python 3.12+ and uv
- Rust toolchain (for the Tauri app)
- Obsidian with a vault you want to use
- Java 21+ (only if you run `signal-cli` outside Docker)
- Optional: Ollama for local models

### 1. Clone and configure

```bash
git clone https://github.com/<your-username>/bayt-al-hikma.git
cd bayt-al-hikma
cp .env.example .env
```

Edit `.env`:

```bash
VAULT_PATH=/path/to/your/ObsidianVault
DATABASE_URL=postgresql://bayt:bayt@localhost:5432/bayt
REDIS_URL=redis://localhost:6379
CHROMA_URL=http://localhost:8000

# Model providers (use any subset)
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
OPENROUTER_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434

# Sources
SIGNAL_ACCOUNT=+49...
SIGNAL_GROUP_ALLOWLIST=groupId1,groupId2
X_BEARER_TOKEN=
X_MONTHLY_BUDGET_USD=10
```

### 2. Start the core services

```bash
docker compose -f infra/docker-compose.yml up -d
# postgres, redis, chroma, litellm, rsshub, signal-cli, langfuse
```

### 3. Link Signal

```bash
docker compose -f infra/docker-compose.yml exec signal-cli \
  signal-cli link -n "Bayt al-Hikma"
```

Scan the QR code from Signal on your phone: **Settings → Linked devices → Link new device**. The linked device only receives messages from now on. To import older history, export it from Signal Desktop and run `pnpm ingest:signal-backfill <export-path>`.

### 4. Run the API and the first brief

```bash
cd apps/api
uv sync
uv run bayt migrate
uv run bayt ingest --once
uv run bayt brief --date today
```

The brief appears in `Daily/` inside your vault.

### 5. Run the desktop app (Phase 2+)

```bash
pnpm install
pnpm --filter desktop tauri dev
```

## Vault conventions

```text
Vault/
  Inbox/      # AI-created notes waiting for review
  Daily/      # daily briefs
  Topics/     # evergreen topic notes
  Projects/   # per-project notes, Signal logs
  Sources/    # saved articles and threads
  _system/    # interest profile, agent prompts, skills
```

Every generated note carries frontmatter:

```yaml
---
type: brief
created: 2026-12-15
sources: [signal:core-team, rss:simonwillison]
topics: [agents, rag]
ai_generated: true
reviewed: false
run_id: 8f2c
---
```

Agents write only into `Inbox/` and `Daily/`, and inside `<!-- ai:start -->` / `<!-- ai:end -->` blocks. They never overwrite your own text.

## Privacy

- Runs locally or on your own server. No telemetry.
- Signal content is routed to local models unless you opt in per group.
- API keys stay in `.env` or the OS keychain.
- Tell the people in any Signal group you connect that a bot is reading it.
- X data is fetched through the official API only. No scraping.

## Roadmap

- [ ] **Phase 1, Foundation:** vault watcher, Signal and RSS ingest, Postgres and Chroma, daily brief
  - Gate: the brief is useful 5 of 7 days
- [ ] **Phase 2, Dashboard:** Tauri app, Today, Feed, Topics and Ask views, keyboard triage
  - Gate: the app replaces manual feed checking
- [ ] **Phase 3, Agents:** OpenWorker in app, Hermes cron and chat, Signal digest and tasks, X lists, cost meter
  - Gate: spend stays under the monthly budget
- [ ] **Phase 4, Notion layer:** BlockNote editor, database views, command palette, weekly review

## Inspiration

- [Aether](https://github.com/mikevalstar/aether): dashboard and agents backed by an Obsidian vault
- [Horizon](https://github.com/Po1nt9/Horizon): LLM-scored multi-source daily briefings
- [Auto-News](https://github.com/finaldie/auto-news): multi-source LLM news aggregator
- [Khoj](https://github.com/khoj-ai/khoj): self-hosted second brain
- [RSSHub](https://github.com/DIYgod/RSSHub): feeds for sites that have none
- [Obsidian Local REST API](https://github.com/coddingtonbear/obsidian-local-rest-api): REST and MCP access to a vault

## License

MIT (to be confirmed).
