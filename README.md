# AI Sales & Customer Operations Agent

An AI sales and support agent for online supplement stores. It answers from the
real catalog, recommends products, and hands the conversation to a human when
needed.

> **نبذة بالعربي:** مساعد مبيعات ودعم بالذكاء الاصطناعي لمتجر مكملات. بيرد على
> العملاء بالعربية (مصرية وفصحى) والإنجليزية والفرانكو من كتالوج المتجر الحقيقي،
> بيرشّح المنتجات حسب الهدف والميزانية، وبيحوّل المحادثة لموظف عند الحاجة (شكوى،
> سؤال صحي، حالة طلب). لوحة تحكم للموظفين لمتابعة المحادثات والتحويلات وجودة الردود.

## Why use this?

- **Answers from real data:** prices, sizes, flavors, and product links come from
  the imported catalog, never from the model's memory. The output guard blocks
  anything ungrounded.
- **Deterministic where it matters:** category browsing, budgets ("anything
  under 2000"), and product sizes are rendered by code; the model explains,
  advises, and relays — it does not invent facts.
- **Safe by design:** health questions, complaints, and order or payment issues
  are handed to a human through fixed pre-router rules, not the model's
  judgment. Unconditional refund/replacement promises are blocked by the guard.
- **Arabic first:** Egyptian Arabic, Arabizi (Franco), and English — including
  Arabic number-word budgets ("أقل من ألفين") and attached-word matching.
- **Human in the loop:** staff take over from the dashboard, reply, add internal
  notes, and hand the chat back to the AI.
- **Cheap to run:** a daily model-call cap, one-shot price repair, and an
  optional fallback model.
- **Quality loop built in:** staff rate AI replies, blocked replies enter a
  review queue, and missing-information handoffs surface as knowledge gaps.

## Status

| Area | State |
|---|---|
| Catalog import and search (Arabic normalization, synonyms, brand aliases) | Working |
| AI agent: deterministic funnel, tools, output guard, optional fallback | Working (playground in development mode only) |
| Conversation backend: state machine, job queue, worker, handoff | Working, covered by tests |
| Staff dashboard inbox (take over, internal notes, tags, snooze, assignment, saved replies) | Working (API-backed) |
| Staff handoff alerts (toast + sound + browser notification, with a toggle) | Working, covered by tests |
| Real analytics (handoff reasons, blocked replies, knowledge gaps, staff feedback) | Working |
| Dashboard products page | Not rebuilt yet (the earlier demo-data version was removed) |
| Website chat widget: token sessions, polling with backoff, handoff and staff replies, AR/EN UI toggle | Working, covered by tests |
| Telegram channel | Optional — polling starts when `TELEGRAM_BOT_TOKEN` is set |
| WhatsApp channel | Planned (nothing feeds WhatsApp messages into the queue yet) |

## Quick start

### Prerequisites

- Python 3.11+
- Node.js 20+
- An API key for **one** LLM provider: SovereignEG, OpenRouter, or Google Gemini

SQLite is bundled — no Docker or Redis required. The API runs as a single
process (never `--workers`): the worker, rate limiters, and login throttling
are in-process by design.

### 1. Configure environment

```bash
cp .env.example .env   # Windows PowerShell: Copy-Item .env.example .env
```

Fill in at least:

| Variable | Notes |
|---|---|
| `SESSION_SECRET` | Any long random string (staff login breaks with 503 without it). Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `SEED_OWNER_EMAIL` / `SEED_OWNER_PASSWORD` | Your dashboard login |
| `AI_PROVIDER` + that provider's key/model | `openrouter`, `sovereigneg`, or `gemini` |
| `KNOWLEDGE_CONTEXT_MAX_CHARS` | Set explicitly (e.g. `14000`); the knowledge importer fails loudly when empty |

Lifecycle values (`AUTO_RESOLVE_HOURS`, `REOPEN_WINDOW_HOURS`,
`AI_JOB_MAX_ATTEMPTS`) are optional but recommended: leaving them empty disables
auto-resolve and same-conversation reopening. `APP_ENV=development` mounts the
playground API and allows the session cookie over plain HTTP for local demos.

### 2. Install dependencies

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
cd frontend && npm install && cd ..
```

### 3. Database and data

```bash
alembic -c database/alembic.ini upgrade head
python -m backend.scripts.seed_owner   # uses SEED_OWNER_* from .env
python -m backend.scripts.seed_data    # imports catalog + policies/FAQs from Data/source/
python -m backend.scripts.check_llm    # verifies the selected provider (text + tools)
```

### 4. Run

Terminal 1 — API:

```bash
uvicorn backend.main:app --reload
```

Terminal 2 — frontend:

```bash
cd frontend && npm run dev
```

### 5. Open the app

Use **one hostname consistently** (`localhost` recommended) — the frontend
derives the API URL from the page hostname, and a mismatched hostname drops the
session cookie, which looks like a failed login.

| URL | What it is |
|---|---|
| `http://localhost:3000/widget` | Customer chat (full page) |
| `http://localhost:3000/inbox` | Staff dashboard (log in with the seed owner) |
| `http://localhost:3000/analytics` | Real operational analytics |
| `http://localhost:3000/playground` | Developer playground (development mode only) |

**Try it end to end:** in the widget send `السلام عليكم`, then
`عايز واي بروتين أقل من 2000`, pick a product, then ask `ابعتلي الرابط`.
For a handoff, ask about an order (`عايز أستفسر عن طلبي رقم 1234`) or a health
topic, then answer from the inbox — the staff reply appears in the widget.

<details>
<summary>Windows PowerShell quick reference</summary>

```powershell
Copy-Item .env.example .env          # then edit .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic -c database/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m backend.scripts.seed_owner
.\.venv\Scripts\python.exe -m backend.scripts.seed_data
.\.venv\Scripts\python.exe -m backend.scripts.check_llm
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload   # terminal 1
cd frontend; npm install; npm run dev                              # terminal 2
```

</details>

## Configuration

Copy `.env.example` to `.env` (never commit it). The important groups:

| Group | Variables |
|---|---|
| App and database | `APP_ENV`, `DATABASE_URL`, `SESSION_SECRET`, `SESSION_COOKIE_SECURE`, `FRONTEND_ORIGIN` |
| LLM primary | `AI_PROVIDER`, plus that provider's key/base URL/model (`OPENROUTER_*`, `SOVEREIGNEG_*`, or `GEMINI_*`) |
| LLM fallback (optional) | `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL` (both required, uses the fallback provider's own key) |
| Safety and cost | `LLM_STARTUP_CHECK`, `LLM_MAX_CALLS_PER_DAY`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_TOOL_ROUNDS` |
| Owner account | `SEED_OWNER_EMAIL`, `SEED_OWNER_PASSWORD`, `SEED_OWNER_NAME` |
| Conversation lifecycle | `AUTO_RESOLVE_HOURS`, `REOPEN_WINDOW_HOURS`, `BUSINESS_HOURS_TEXT`, `AI_JOB_MAX_ATTEMPTS` |
| Agent behaviour | `AGENT_MODE` (`gate` default, or `agent_led`), `KNOWLEDGE_CONTEXT_MAX_CHARS`, `HISTORY_MESSAGE_LIMIT` |
| Website chat limits | `CHAT_MAX_MESSAGE_CHARS`, `CHAT_MAX_MESSAGES_PER_HOUR`, `CHAT_SESSIONS_PER_IP_PER_HOUR` |
| Widget embedding | `WIDGET_ALLOWED_ORIGINS` |
| Telegram (optional) | `TELEGRAM_BOT_TOKEN` |

`WIDGET_ALLOWED_ORIGINS` is a comma- or space-separated list of store origins
allowed to frame `/widget`. Empty means same-origin only. Every other frontend
route, including the dashboard, is served with `frame-ancestors 'none'` and
`X-Frame-Options: DENY`.

`LLM_STARTUP_CHECK=on` (default) spends two model calls on every backend start
probing the provider. Set it to `off` for frequent local restarts.

## Commands

| Command | What it does |
|---|---|
| `uvicorn backend.main:app --reload` | Run the API (single process; never use `--workers`) |
| `alembic -c database/alembic.ini upgrade head` | Apply migrations |
| `alembic -c database/alembic.ini heads` / `current` | Show migration head / applied revision |
| `python -m backend.scripts.seed_owner` | Create the owner account |
| `python -m backend.scripts.seed_data` | Import the catalog and policies |
| `python -m backend.scripts.check_llm [--all]` | Validate the model (and the fallback) |
| `python -m backend.scripts.check_data` | Read-only data quality report and gap list |
| `python -m backend.scripts.scan_secrets` | Scan for committed secrets |
| `pytest` | Run all tests (backend + AI + database; no real LLM calls) |
| `python -m backend.scripts.e2e_chat` | Fake end-to-end scenarios (no quota) |
| `cd frontend && npm test` | Frontend unit + framing-header suites |
| `cd frontend && npm run lint` / `npm run build` | Lint / production build |
| `python -m ai.evals.run --limit 10` | Live evaluation (uses your LLM quota — keep `--limit` low) |

## Architecture

```mermaid
flowchart LR
    C[Customer<br/>website chat widget<br/>Telegram - optional] --> B[Backend - FastAPI]
    B --> Q[(ai_jobs queue)]
    Q --> W[Worker]
    W --> R[Pre-router rules:<br/>health, complaint, order, human]
    R --> F[Deterministic funnel<br/>browse, budget, sizes, links]
    F --> A[AI agent + catalog tools]
    A --> D[(SQLite catalog)]
    A --> G[Output guard]
    F --> G
    G --> W
    W --> S[Staff dashboard - Next.js<br/>inbox + analytics]
```

Four top-level folders, one dependency direction:

| Folder | Role |
|---|---|
| `database/` | Models, migrations, catalog search (imports neither `ai/` nor `backend/`) |
| `ai/` | Rules, funnel, prompts, tools, output guard, evals (imports `database/` only) |
| `backend/` | API, conversations, worker, importers (imports `ai/` and `database/`) |
| `frontend/` | Dashboard, playground, widget (Next.js) |

The rule is `backend → ai → database`; a test enforces it. The funnel renders
catalog facts deterministically and the model relays them; on turns the funnel
cannot map, the model answers with tools and the guard validates every price,
link, and claim before anything is sent.

## Data

The repository is private, so the real catalog is a committed dataset:

- `Data/source/` — the approved `Main Products` workbook and the policy/FAQ JSON the importers read. This is the only dataset the database is built from.
- `Data/clean/` — the importer's cleaned catalog (`products_clean.json`) and cleaning report.
- `Data/private/` — raw exports, store identifiers, and DB backups (gitignored).
- `Data/work/` — local reports, diagnostics, and demo recordings (gitignored).
- `Data/archive/` — superseded exports kept locally (gitignored).

No synthetic, sample, or demo product data is ever loaded into the database;
unit tests use small in-memory fixtures only. The store's real brands and
product URLs are kept in the catalog (SID Open Item 6); only the app's own
name, logo, and page titles avoid the store identity.

Rebuild the catalog and knowledge base from source, then verify:

```bash
pytest                                   # unit and integration tests (no real LLM calls)
python -m backend.scripts.scan_secrets   # secrets scan
cd frontend && npm test                  # widget tests + framing headers (starts its own server)
```

## Customization

| To change | Edit |
|---|---|
| The agent's prompt | `ai/prompts.py` |
| Hard handoff rules (health, complaint, order) | `ai/rules.yaml` |
| Funnel reply templates | `ai/render.py` |
| Output-guard checks | `ai/output_guard.py` |
| Search synonyms, brand aliases, product types, goals | `database/search/*.yaml` |
| Catalog import mapping | `backend/ingestion/` |
| Staff saved replies | `frontend/src/lib/saved-replies.ts` |

## Troubleshooting

| Problem | Fix |
|---|---|
| Login keeps returning to the login page | Open the app via one hostname consistently (`localhost`); the API URL follows the page hostname, and a mismatch drops the session cookie |
| Login returns 503 | `SESSION_SECRET` is not set |
| Login works on localhost but not over HTTP with Secure cookies | Set `SESSION_COOKIE_SECURE=false` for local HTTP, or use `APP_ENV=development` |
| Every reply is an empty handoff | The model name is invalid or the key expired: run `python -m backend.scripts.check_llm` |
| Daily call cap reached | Raise `LLM_MAX_CALLS_PER_DAY`, wait for the reset, or set `LLM_STARTUP_CHECK=off` to stop burning two calls per restart |
| Provider returns 429 or 503 | Free-tier limit: configure a fallback model, or wait |
| Empty product lists | Run migrations, then `seed_data` |
| Startup fails with an LLM message | Fix the model/provider config, or set `LLM_STARTUP_CHECK=off` for offline work |
| `database disk image is malformed` after copying the DB | The database runs in WAL mode — never copy `app.db` alone while servers have run. Use SQLite's backup API (or stop all servers and copy `-wal`/`-shm` together) |
| Port already in use / another dev server running | Stop the older `uvicorn`/`next dev` process on 8000/3000 and restart |
| A category or brand is not recognised in Arabic | Extend the synonyms/aliases in `database/search/*.yaml`, then run `check_data` |

## License

Private project. All rights reserved.
