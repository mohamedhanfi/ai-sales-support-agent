# AI Sales & Customer Operations Agent

An AI system for e-commerce stores that combines customer support and sales assistance over **Website Live Chat** and **WhatsApp Business**. It helps customers understand and compare products, answers questions about prices and store policies, and hands the conversation to a human when needed. The goal is a strong working demo, not a full SaaS: the system starts with a single agent (a small direct tool-calling loop, no agent framework) and a modular design that allows adding agents and channels later without a rebuild. The staff dashboard is Arabic RTL only; the AI and the website widget answer in the customer's language.

This is a local demo, not a production multi-tenant setup.

## Documentation

- [Docs/](Docs/) — the implementation document (SID) and the dashboard visual prototype:
  - [Docs/AI_Sales_Customer_Operations_Agent_SID.md](Docs/AI_Sales_Customer_Operations_Agent_SID.md)
  - [Docs/dashboard-prototype.html](Docs/dashboard-prototype.html)
- [AGENTS.md](AGENTS.md) — execution rules, dependency rules, data/git safety rules, and commands.

## Data

Real-store raw files live in the gitignored `Data/private/` and are used as a dataset only. They must never be committed, and the store's name or identifiers must never appear in code, docs, tests, prompts, or logs. Only anonymized outputs belong in `Data/demo/`.

## Setup and run

Run all Python commands from the repository root.

| Task | Command |
|---|---|
| Python env | `python -m venv .venv` then activate it |
| Setup | `pip install -r requirements.txt -r requirements-dev.txt` |
| Frontend setup | `cd frontend` then `npm install` |
| Migrations | `alembic -c database/alembic.ini upgrade head` |
| API | `uvicorn backend.main:app --reload` |
| Frontend | `cd frontend` then `npm run dev` |
| Scripts | `python -m backend.scripts.<name>` |
| Tests | `pytest` |
| Evals (deterministic) | `python -m ai.evals.run` |
| Evals (live, needs the key) | `python -m ai.evals.run --live --limit 5` |

The API runs at `http://localhost:8000` and the dashboard at `http://localhost:3000`. Copy `.env.example` to `.env` and `frontend/.env.example` to `frontend/.env.local` and fill in the values you need; only the example files are committed.

### AI provider

The agent calls OpenRouter's OpenAI-compatible chat-completions API directly with `httpx`. Set `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL`, and `OPENROUTER_MODEL` in `.env`. The worker starts with the API only when all Phase 2 and Phase 3 variables are set; otherwise the API logs one warning naming the missing variables and keeps serving without a worker.

Free models have low request and daily limits, and their providers **may log prompts**. Keep real customer data out of tests, evals, and the playground.

### Live evaluation

`python -m ai.evals.run --live --limit N` runs a small batch, caches each case's result under `ai/evals/results/` (gitignored) so a later run resumes, backs off on 429, and stops before `LLM_MAX_CALLS_PER_DAY`. Use `--refresh` to ignore the cache.

### Development playground (remove before deployment)

With `APP_ENV=development` the API mounts `POST /api/dev/reply` and the frontend serves `http://localhost:3000/playground`. The page is an Arabic RTL chat box that shows the action, handoff or blocked reason, tool calls and sources, latency, tokens, and model, plus a raw-JSON toggle. It persists nothing, has no auth, and never executes a handoff.

**This is a development tool only.** It must be removed or disabled (`APP_ENV` left at `production`) before any deployment.

## Layout

- `ai/` — AI service and stable `generate_reply()` interface (imports `database/` only)
- `backend/` — FastAPI app (imports `ai/` and `database/`)
- `database/` — SQLAlchemy models, Alembic migrations, search helpers (imports neither)
- `frontend/` — Next.js dashboard

The dashboard screens currently run on clearly labelled demo data; the only backend call wired so far is `GET /api/health`.
