# AGENTS.md

Rules for anyone (human or coding agent) working in this repository. The source of truth is the SID: `Docs/AI_Sales_Customer_Operations_Agent_SID.md`. If a request conflicts with the SID, stop and ask.

## Index

- `Docs/AI_Sales_Customer_Operations_Agent_SID.md` — implementation document (SID)
- `Docs/dashboard-prototype.html` — visual reference for the Arabic RTL dashboard
- `README.md` — setup and run commands
- `Data/source/` — committed real catalog workbook and policy/FAQ JSON (the only dataset)
- `Data/clean/` — committed importer output and cleaning report
- `backend/tests/test_real_source.py` — integration test that imports the real workbook
- `frontend/src/app/playground/page.tsx` — development-only AI playground (never part of a deployment)

## Execution rules (SID Section 0, condensed)

1. Work on **one phase at a time**, starting with Phase 0. Never implement several phases at once.
2. After each phase, report what was done, what was not done, and the test results.
3. Do not start the next phase before the current one is reviewed and approved.
4. Do not add features outside the MVP scope without approval.
5. No RAG, vector databases, or multi-agent crews in the first release.
6. Before proposing an architectural change, state the reason, alternatives, and impact.
7. Never use the real store's name or identity in the app's own name, logo, or page titles. The catalog keeps real brands and product URLs; those are data, not branding.
8. Never invent configuration values or default secrets; open items are resolved when the related phase starts.
9. Never claim WhatsApp works before a real inbound message is received and a real reply is delivered.
10. The foundation (FastAPI + Next.js) must run before any AI or WhatsApp logic.

## Dependency rules (SID Section 12.2)

1. Dependencies point one way: `backend → ai → database` and `backend → database`. `ai/` never imports `backend/`; `database/` imports neither.
2. `ai/` knows nothing about conversations, channels, or HTTP. It receives everything as arguments, except product lookups, which go through `database/`.
3. `ai/` never changes conversation state and never writes messages. Handoff is returned in the result, and `backend/` executes it.
4. The pre-router and the output guard are pure functions in `ai/` that return a decision; `backend/` applies it.
5. `backend/` writes `ai_runs` from the data in the result.
6. `backend/tests/test_import_boundaries.py` scans imports and fails if rules 1–2 are violated.

## Data and Git safety (SID Section 12.6)

- The repository is **private**, so the real catalog is a committed dataset.
- `Data/source/` (real workbook + policy/FAQ JSON) and `Data/clean/` (importer output) are tracked. `Data/work/`, `Data/archive/`, and `Data/private/` are gitignored.
- Never load synthetic, sample, or demo products into the database. Product data comes only from `Data/source/`; tests use in-memory fixtures.
- Real brand names and product URLs may appear in tracked data, the catalog UI, and test fixtures. Only the app's own name, logo, and page titles avoid the store identity.
- Only `.env.example` files are committed. Never create or commit a real `.env` / `.env.local`, a database file, a backup, or eval results, and never expose secrets in the frontend or logs.
- Do not invent configuration values. Fields marked "decided later" in SID Section 12.5 stay empty.
- Before any commit, run `git status` and `python -m backend.scripts.scan_secrets`. Nothing from `Data/work/`, `Data/archive/`, `Data/private/`, `database/storage/`, or any `.env` file may be staged.
- If a secret or `.env` file was committed: remove it from tracking, rotate the credential, and treat a pushed secret as leaked.

## Commands (SID Section 12.4)

Run all Python commands from the repository root.

| Task | Command |
|---|---|
| Setup | `pip install -r requirements.txt -r requirements-dev.txt` |
| Migrations | `alembic -c database/alembic.ini upgrade head` |
| Seed data | `python -m backend.scripts.seed_data` (products + policies/FAQs from `Data/source/`) |
| Check the LLM model | `python -m backend.scripts.check_llm [--all]` |
| Secrets scan | `python -m backend.scripts.scan_secrets` |
| API | `uvicorn backend.main:app --reload` |
| Scripts | `python -m backend.scripts.<name>` |
| Tests | `pytest` |
| Evals (manual) | `python -m ai.evals.run` (add `--live --limit N` to stay inside free-tier limits) |
| Frontend | `cd frontend`, `npm install`, `npm run dev` |
