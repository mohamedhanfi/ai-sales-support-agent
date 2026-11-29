# AI Sales & Customer Operations Agent

An AI sales and support agent for online supplement stores. It answers from the real catalog, recommends products, and hands the conversation to a human when needed.

> **نبذة بالعربي:** مساعد مبيعات ودعم بالذكاء الاصطناعي لمتجر مكملات. بيرد على العملاء بالمصري والخليجي والإنجليزي من كتالوج المتجر الحقيقي، بيرشّح ويقارن المنتجات، وبيحوّل المحادثة لموظف لما يحتاج (شكوى، سؤال صحي، حالة طلب). لوحة تحكم للموظفين لمتابعة المحادثات.

## Why use this?

- **Answers from real data:** prices, sizes, flavors, and product links come from the imported catalog, never from the model's memory.
- **Safe by design:** health questions, complaints, and order or payment issues go to a human through fixed rules, not through the model's judgment.
- **Arabic first:** Egyptian and Gulf Arabic, Arabizi, and English.
- **Human in the loop:** staff take over from the dashboard, reply, and hand the chat back to the AI.
- **Cheap to run:** free-tier LLM with an automatic fallback model, and a daily call cap.

## Status

| Area | State |
|---|---|
| Catalog import and search (Arabic normalization, synonyms, brand aliases) | Working |
| AI agent: rules, tools, output guard, model fallback | Working (try it in the playground) |
| Conversation backend: state machine, job queue, worker, handoff | Working, covered by tests |
| Staff dashboard: login and inbox (API-backed) | Working |
| Dashboard products and analytics pages | Demo data for now |
| Agent-led conversation flow and the new prompt | In progress |
| Website chat widget and WhatsApp channel | Planned (nothing yet feeds messages into the queue) |

## Quick start

Prerequisites: Python 3.11+ and Node.js 20+ (check the exact versions in `requirements.txt` and `frontend/package.json`), and an API key for the LLM provider set in `.env` (Gemini free tier or OpenRouter). SQLite is bundled; no Docker or Redis.

```bash
# 1. Backend setup
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env                                     # then fill in your key and a SESSION_SECRET

# 2. Database and data
alembic -c database/alembic.ini upgrade head
python -m backend.scripts.seed_owner                     # needs SEED_OWNER_EMAIL / SEED_OWNER_PASSWORD in .env
python -m backend.scripts.seed_data                      # imports the catalog and policies

# 3. Run
uvicorn backend.main:app --reload                        # API on http://localhost:8000
cd frontend && npm install && npm run dev                # UI on http://localhost:3000
```

Open `http://localhost:3000/playground` to chat with the agent. If the model name is wrong, run `python -m backend.scripts.check_llm`.

## Configuration

Copy `.env.example` to `.env` (never commit it). The important groups:

| Group | Variables |
|---|---|
| App and database | `APP_ENV`, `DATABASE_URL`, `SESSION_SECRET`, `FRONTEND_ORIGIN` |
| LLM primary | `AI_PROVIDER`, the provider key and model variables |
| LLM fallback (optional) | `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL` |
| Safety and cost | `LLM_STARTUP_CHECK`, `LLM_MAX_CALLS_PER_DAY`, `LLM_TIMEOUT_SECONDS` |
| Owner account | `SEED_OWNER_EMAIL`, `SEED_OWNER_PASSWORD`, `SEED_OWNER_NAME` |

Replace every empty value yourself; the file lists exactly what the code reads.

## Commands

| Command | What it does |
|---|---|
| `uvicorn backend.main:app --reload` | Run the API (single process; never use `--workers`) |
| `alembic -c database/alembic.ini upgrade head` | Apply migrations |
| `python -m backend.scripts.seed_owner` | Create the owner account |
| `python -m backend.scripts.seed_data` | Import the catalog and policies |
| `python -m backend.scripts.check_llm [--all]` | Validate the model (and the fallback) |
| `python -m backend.scripts.check_data` | Read-only data quality report and gap list |
| `python -m backend.scripts.scan_secrets` | Scan for committed secrets |
| `pytest` | Run all tests |
| `python -m ai.evals.run --limit 10` | Live evaluation (uses your LLM quota) |

## Architecture

```mermaid
flowchart LR
    C[Customer<br/>website chat / WhatsApp - planned] --> B[Backend - FastAPI]
    B --> Q[(ai_jobs queue)]
    Q --> W[Worker]
    W --> R[Rules: human, health,<br/>complaint, order]
    R --> A[AI agent + tools]
    A --> D[(SQLite catalog)]
    A --> G[Output guard]
    G --> W
    W --> S[Staff dashboard - Next.js]
```

Four top-level folders, one dependency direction:

| Folder | Role |
|---|---|
| `database/` | Models, migrations, catalog search |
| `ai/` | Rules, tools, prompts, guard, evals (imports `database/` only) |
| `backend/` | API, conversations, worker, importers (imports `ai/` and `database/`) |
| `frontend/` | Dashboard, playground, widget (Next.js) |

The rule is `backend → ai → database`; a test enforces it.

## Data

<<<<<<< HEAD
The repository is private, so the real catalog is a committed dataset:

- `Data/source/` — the approved `Main Products` workbook and the policy/FAQ JSON the importers read. This is the only dataset the database is built from.
- `Data/clean/` — the importer's cleaned catalog (`products_clean.json`) and cleaning report.
- `Data/private/` — raw exports, store identifiers, and DB backups (gitignored).
- `Data/work/` — local reports and diagnostics (gitignored).
- `Data/archive/` — superseded exports kept locally (gitignored).

No synthetic, sample, or demo product data is ever loaded into the database; unit tests use small in-memory fixtures only. The store's real brands and product URLs are kept in the catalog (SID Open Item 6); only the app's own name, logo, and page titles avoid the store identity.

Rebuild the catalog and knowledge base from source, then scan the tracked files:
=======
- The catalog source lives in `Data/source/`, cleaned outputs in `Data/clean/`. This repository is **private**, and these files are tracked on purpose.
- `Data/private/`, `Data/work/`, `.env`, and the local database are ignored.
- Customer messages are sent to your LLM provider. Free tiers may log prompts, so do not use real customer data when testing on a free tier.

## Testing
>>>>>>> 80fac12c7519d7f0d1ef75134ef97ef5e2f069a6

```bash
pytest                                   # unit and integration tests (no real LLM calls)
python -m backend.scripts.scan_secrets   # secrets scan
```

The live evaluation calls the real model, so use `--limit` and watch the daily cap.

## Customization

| To change | Edit |
|---|---|
| The agent's prompt | `ai/prompts.py` |
| Hard handoff rules (health, complaint, order) | `ai/rules.yaml` |
| Search synonyms, brand aliases, product types | `database/search/*.yaml` |
| Catalog import mapping | `backend/ingestion/` |

## Troubleshooting

| Problem | Fix |
|---|---|
| Every reply is an empty handoff | The model name is invalid or the key expired: run `python -m backend.scripts.check_llm` |
| Provider returns 429 or 503 | Free-tier limit: configure a fallback model, or wait |
| Empty product lists | Run migrations, then `seed_data` |
| Startup fails with an LLM message | Fix the model, or set `LLM_STARTUP_CHECK=off` for offline work |

## License

Private project. All rights reserved.
