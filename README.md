# AI Sales & Customer Operations Agent

An AI system for e-commerce stores that combines customer support and sales assistance over **Website Live Chat** and **WhatsApp Business**. It helps customers understand and compare products, answers questions about prices and store policies, and hands the conversation to a human when needed. The goal is a strong working demo, not a full SaaS: the system starts with a single agent (a small direct tool-calling loop, no agent framework) and a modular design that allows adding agents and channels later without a rebuild. The staff dashboard is Arabic RTL only; the AI and the website widget answer in the customer's language.

This is a local demo, not a production multi-tenant setup.

## Documentation

- [Docs/](Docs/) — the implementation document (SID) and the dashboard visual prototype:
  - [Docs/AI_Sales_Customer_Operations_Agent_SID.md](Docs/AI_Sales_Customer_Operations_Agent_SID.md)
  - [Docs/dashboard-prototype.html](Docs/dashboard-prototype.html)
- [AGENTS.md](AGENTS.md) — execution rules, dependency rules, data/git safety rules, and commands.

## Data

The repository is private, so the real catalog is a committed dataset:

- `Data/source/` — the approved `Main Products` workbook and the policy/FAQ JSON the importers read. This is the only dataset the database is built from.
- `Data/clean/` — the importer's cleaned catalog (`products_clean.json`) and cleaning report.
- `Data/private/` — raw exports, store identifiers, and DB backups (gitignored).
- `Data/work/` — local reports and diagnostics (gitignored).
- `Data/archive/` — superseded exports kept locally (gitignored).

No synthetic, sample, or demo product data is ever loaded into the database; unit tests use small in-memory fixtures only. The store's real brands and product URLs are kept in the catalog (SID Open Item 6); only the app's own name, logo, and page titles avoid the store identity.

Rebuild the catalog and knowledge base from source, then scan the tracked files:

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
| Check the LLM model | `python -m backend.scripts.check_llm [--all]` |
| API | `uvicorn backend.main:app --reload` |
| Frontend | `cd frontend` then `npm run dev` |
| Scripts | `python -m backend.scripts.<name>` |
| Tests | `pytest` |
| Evals (deterministic) | `python -m ai.evals.run` (or `--funnel-only` for the catalog journeys) |
| Evals (live, needs the key) | `python -m ai.evals.run --live --limit 5` |

The API runs at `http://localhost:8000` and the dashboard at `http://localhost:3000`. Copy `.env.example` to `.env` and `frontend/.env.example` to `frontend/.env.local` and fill in the values you need; only the example files are committed.

### AI provider

Two providers are supported behind the same interface; choose one with `AI_PROVIDER`.

**OpenRouter (default):** set `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL`, and `OPENROUTER_MODEL` in `.env`. The OpenRouter key used during the project audit was expired; issue your own key if you choose this provider.

**Google Gemini:** set `AI_PROVIDER=gemini` and fill the Gemini block:

```env
AI_PROVIDER=gemini
GEMINI_API_KEY=your-ai-studio-key
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta
# Model availability changes; run the check command after any change.
GEMINI_MODEL=gemini-3.5-flash-lite
```

The Gemini path uses the native `generateContent` endpoint with function calling, sends the key in the `x-goog-api-key` header (not the URL), and enforces `LLM_MAX_CALLS_PER_DAY` the same way as OpenRouter. Only the selected provider's credentials are required; the app fails loudly with the missing variable names if one is absent.

Model IDs change weekly. Before relying on a model, run:

```bash
python -m backend.scripts.check_llm          # primary only
python -m backend.scripts.check_llm --all    # primary + fallback
```

It rejects display-style names (spaces or capitals), sends a tiny prompt, forces one tool call, and prints the provider, model, latency, and the provider's error message. It never prints the key.

**Fallback model (optional):** set both variables to enable one fallback attempt per LLM call:

```env
LLM_FALLBACK_PROVIDER=gemini
LLM_FALLBACK_MODEL=gemini-3.5-flash-lite
```

The fallback uses its own provider's key (`GEMINI_API_KEY` or `OPENROUTER_API_KEY`). If either variable is empty the chain is off. A 429, 5xx, timeout, network error, 404/retired model, empty reply, or a tool call that is still malformed after one retry switches to the fallback; a 400 caused by our own request does not. Both models share `LLM_MAX_CALLS_PER_DAY`, so every provider call is counted. If both fail, the turn still ends in the existing system-error handoff. The model that actually answered is stored in `ai_runs.model`, and the fallback flag is kept in the run's `tool_calls` metadata.

**Startup check:** when `APP_ENV` is not `test`, the API probes the primary model once at startup. A healthy primary continues; a failed primary with a working fallback logs a warning and continues; otherwise startup fails with the provider's message. Set `LLM_STARTUP_CHECK=off` for offline development.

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

The Inbox screen uses the conversation API. The other dashboard screens (products, analytics, demo store, widget) currently run on clearly labelled demo data; the development playground uses `POST /api/dev/reply`.
