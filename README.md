# AI Sales & Customer Operations Agent

An AI system for e-commerce stores that combines customer support and sales assistance over **Website Live Chat** and **WhatsApp Business**. It helps customers understand and compare products, answers questions about prices and store policies, and hands the conversation to a human when needed. The goal is a strong working demo, not a full SaaS: the system starts with a single agent (a small direct tool-calling loop, no agent framework) and a modular design that allows adding agents and channels later without a rebuild. The staff dashboard is Arabic RTL only; the AI and the website widget answer in the customer's language.

This is a local demo, not a production multi-tenant setup.

## Documentation

- [Docs/](Docs/) — the implementation document (SID) and the dashboard visual prototype:
  - [Docs/AI_Sales_Customer_Operations_Agent_SID.md](Docs/AI_Sales_Customer_Operations_Agent_SID.md)
  - [Docs/dashboard-prototype.html](Docs/dashboard-prototype.html)
- [AGENTS.md](AGENTS.md) — execution rules, dependency rules, data/git safety rules, and commands.

## Data

The repository is private, so the real catalog is the dataset — but it stays on disk and out of Git:

- `Data/private/` — the real `Main Products` workbook, the flattened policy/FAQ JSON, the importer's cleaned catalog and report, and DB backups. This is the only dataset the database is built from.
- `Data/work/` — local reports, diagnostics (gitignored).
- `Data/archive/` — superseded exports kept locally (gitignored).

No synthetic, sample, or demo product data is ever loaded into the database; unit tests use small in-memory fixtures only. The store's real brands and product URLs are kept in the catalog (SID Open Item 6); only the app's own name, logo, and page titles avoid the store identity.

Rebuild the catalog and knowledge base from source:

```bash
python -m backend.scripts.seed_data
python -m backend.scripts.scan_secrets
```

## Setup and run

Run all Python commands from the repository root.

| Task | Command |
|---|---|
| Python env | `python -m venv .venv` then activate it |
| Setup | `pip install -r requirements.txt -r requirements-dev.txt` |
| Frontend setup | `cd frontend` then `npm install` |
| Migrations | `alembic -c database/alembic.ini upgrade head` |
| Seed products + knowledge | `python -m backend.scripts.seed_data` |
| Secrets scan | `python -m backend.scripts.scan_secrets` |
| API | `uvicorn backend.main:app --reload` |
| Frontend | `cd frontend` then `npm run dev` |
| Scripts | `python -m backend.scripts.<name>` |
| Tests | `pytest` |
| Evals (deterministic) | `python -m ai.evals.run` (or `--funnel-only` for the catalog journeys) |
| Evals (live, needs the key) | `python -m ai.evals.run --live --limit 5` |

The API runs at `http://localhost:8000` and the dashboard at `http://localhost:3000`. Copy `.env.example` to `.env` and `frontend/.env.example` to `frontend/.env.local` and fill in the values you need; only the example files are committed.

### AI provider

Two providers are supported behind the same interface; choose one with `AI_PROVIDER`.

**OpenRouter (default):** set `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL`, and `OPENROUTER_MODEL` in `.env`.

**Google Gemini:** set `AI_PROVIDER=gemini` and fill the Gemini block:

```env
AI_PROVIDER=gemini
GEMINI_API_KEY=your-ai-studio-key
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta
GEMINI_MODEL=gemini-2.5-flash
```

The Gemini path uses the native `generateContent` endpoint with function calling, sends the key in the `x-goog-api-key` header (not the URL), and enforces `LLM_MAX_CALLS_PER_DAY` the same way as OpenRouter. Only the selected provider's credentials are required; the app fails loudly with the missing variable names if one is absent.

The worker starts with the API only when all Phase 2 and Phase 3 variables are set; otherwise the API logs one warning naming the missing variables and keeps serving without a worker.

Free models have low request and daily limits, and their providers **may log prompts**. Keep real customer data out of tests, evals, and the playground.

### Catalog funnel

Ordinary catalog browsing is answered by code, not by the model: `category → brand → product → variant → details`, with one budget question and paged lists. Those replies are rendered from the database, so a price or size cannot be invented, and they cost no tokens. The model is still used for policies, availability, comparisons, discounts/samples, complaints, order requests, and anything else the funnel cannot resolve; the output guard runs on every reply either way. `ai_runs.stage` and `ai_runs.llm_called` record which path answered.

### Live evaluation

`python -m ai.evals.run --live --limit N` runs a small batch, caches each case's result under `ai/evals/results/` (gitignored) so a later run resumes, backs off on 429, and stops before `LLM_MAX_CALLS_PER_DAY`. Use `--refresh` to ignore the cache.

### Development playground (remove before deployment)

With `APP_ENV=development` the API mounts `POST /api/dev/reply` and the frontend serves `http://localhost:3000/playground`. The page is an Arabic RTL chat box that shows the action, handoff or blocked reason, funnel stage, whether the LLM was called, tool calls and sources, latency, tokens, and model, plus a raw-JSON toggle and a reset for the funnel state. It persists nothing, has no auth, and never executes a handoff.

**This is a development tool only.** It must be removed or disabled (`APP_ENV` left at `production`) before any deployment.

## Layout

- `ai/` — AI service and stable `generate_reply()` interface (imports `database/` only)
- `backend/` — FastAPI app (imports `ai/` and `database/`)
- `database/` — SQLAlchemy models, Alembic migrations, search helpers (imports neither)
- `Data/` — private dataset and gitignored working folders (see above)
- `frontend/` — Next.js dashboard
- `tests/` — cross-package integration tests (in-memory fixtures)

The dashboard screens currently run on clearly labelled demo data; the only backend call wired so far is `GET /api/health`.
