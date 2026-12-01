# Final Cleanup Plan (Part 8, Step 1)

Read-only inventory, structure proposal, and data verification. No code changed in this step.
Step 2 (execution) requires explicit approval of this plan.

## State check

| Phase | Status | Evidence |
|---|---|---|
| Phase 0 (Project setup) | Done | FastAPI + Next.js run; boundary test passes |
| Phase 1 (Database & ingestion) | Done | 197 products / 229 variants / 10 categories imported; `check_data` exits 0 |
| Phase 2 (Conversation backend) | Done | state machine, jobs, recovery, tests pass |
| Phase 3 (AI service & evals) | Done | pipeline, pre-router, funnel, tools, guard, evals, playground |
| Phase 4 (Dashboard & handoff) | Mostly done | login, inbox, assign/return/resolve, badge, polling; audit F-02/F-20/F-25 open |
| Phase 5 (Website live chat) | **Not done** | UI (`/widget`, `/demo-store`) exists; no chat endpoints, no job producer (F-07) |
| Phase 6 (WhatsApp) | **Not done** | `backend/channels/` is empty (`__init__.py` only) |
| Phase 7 (Products page & analytics) | **Partial** | pages exist but use demo data; no backend products/analytics APIs |

**Adopt-and-delete decision (agent-led vs gate mode):** not made. Per the Part 8 rule, the funnel, pre-router, render, prompt modules, evals harness, and the `AGENT_MODE` flag are **left untouched** in this cleanup. Only the other items below are proposed.

## A. Unused and stale

### A1. Unused code (vulture, min-confidence 80)
- `ai/tests/test_agent_led.py:6` — unused import `SimpleNamespace` (uncertain: may be used in a skipped path; verify before delete).
- `ai/evals/compare.py:116-117` — unused locals `has_price`, `bullet_count` (uncertain: may be intended metrics).
- Everything else reported is a false positive (`cls` in pydantic validators, `kwargs` in mocked `run`, test helpers).

### A2. Unused files
- `Data/work/gemini_runner_block.py` — stale duplicate of `ai/agent.py` (Gemini runner, `_gemini_schema`, `_json_safe`). Lives under the ignored `Data/work/`, so not tracked; delete locally. Risk: low.
- `frontend/src/lib/preview-import.ts` exports `PREVIEW_ROW_LIMIT` and `parseProductRows` are unused (knip); the types `PreviewCell/PreviewProduct/RejectedRow` are unused. Risk: low (uncertain whether planned for a future import UI).
- `frontend/src/components/icons.tsx` exports `SparkIcon` unused. Risk: low.

### A3. Unused configuration
- `.env.example` variables all map to `AISettings` fields (26 variables, 26 fields). `AGENT_MODE` added by origin; default `gate` in code. No orphan variables.
- Reverse check: every `AISettings` field is in `.env.example`. Pass.
- Flags that gate nothing: `AGENT_MODE` gates the agent-led path (used). No dead flags found.

### A4. Unused dependencies
- deptry reports only false positives: `yaml`/`argon2`/`uvicorn`/`pyyaml`/`argon2-cffi` (mapping/imported-via-CLI) and `pytest` in dev deps (expected). No real unused Python dependency.
- Frontend: knip did not report unused packages. No change proposed.

### A5. Duplicated logic
- `Data/work/gemini_runner_block.py` duplicates `ai/agent.py` (stale). Delete (see A2).
- `FunnelTurn` is defined in both `ai/funnel.py` and `ai/evals/run.py` (eval harness redefines it). Marked uncertain — may be intentional for eval isolation. Defer.

### A6. Docs vs reality (known, from F-21 + manual)
- `AGENTS.md` line 10: `Data/source/` description now matches (tracked). Pass.
- `README.md`: Data section matches tracked layout. Pass after the merge.
- SID 12.1/12.6: matches tracked layout. Pass.
- SID still says `LLM_MAX_TOOL_ROUNDS` is "decided later"; code uses 4 (local `.env`). Document the chosen value or leave open. Low risk.
- Remaining drift not re-verified here (F-21 list); Step 2 doc-sync pass will close it.

## B. Structure review

### B1. Files over ~400 lines (proposals, no behavior change)

| File | Lines | Proposed split |
|---|---|---|
| `ai/agent.py` | 1172 | Split into `agent.py` (runners + loop), `agent_tools.py` (tool binding/execution), `agent_fallback.py` (FallbackRunner). Risk: medium (many imports/tests). |
| `backend/ingestion/product_importer.py` | 1084 | Split into `product_importer.py` (orchestration), `product_validation.py` (source guard), `product_cleaning.py` (placeholder/URL cleaning). Risk: medium. |
| `ai/funnel.py` | 1076 | Split by stage: `funnel.py` (resolve/dispatch), `funnel_stages.py` (per-stage handlers), `funnel_budget.py` (parse_budget). Risk: medium. |
| `frontend/src/lib/demo-data.ts` | 922 | Split by entity (products, conversations, analytics). Risk: low (frontend only). |
| `database/search/products.py` | 903 | Split into `products.py` (search), `product_queries.py` (DB queries). Risk: medium. |
| `ai/evals/run.py` | 878 | Split runner vs CLI. Risk: low. |
| `backend/scripts/check_data.py` | 775 | Split report sections. Risk: low. |
| `ai/output_guard.py` | 697 | Split checks (price grounding, fact preservation, URL/markdown). Risk: medium. |
| `ai/prompts.py` | 604 | Split by block (core, consult, knowledge, tool rules). Risk: medium. |
| `ai/service.py` | 598 | Split gate vs agent_led paths. Risk: medium (touches pipeline). |
| `ai/model_check.py` | 538 | Keep (single concern). |
| `ai/tools/payloads.py` | 435 | Keep (single concern). |

All splits are mechanical moves of functions; behavior unchanged. Tests affected: import paths only.

### B2. Target tree (proposed, folders/files only)

```
ai/
  agent/            (agent.py, agent_tools.py, agent_fallback.py)
  funnel/           (funnel.py, funnel_stages.py, funnel_budget.py)
  tools/            (unchanged)
  evals/            (run.py, compare.py, cases.yaml)
  ...
backend/
  api/, conversations/, core/, ingestion/, scripts/
database/
  models/, search/, migrations/, tests/
frontend/
  src/app/, src/components/, src/lib/
```

Rationale: one concern per module; tests sit next to what they test; scripts stay thin; dependency rule `backend -> ai -> database` preserved.

### B3. Settings module proposal

Propose a single grouped settings module at the repository root, e.g. `settings.py` (or `config/settings.py`), with sections: core, database, owner seed, LLM primary, LLM fallback, worker, knowledge, chat limits. Imported by both `ai/` and `backend/`.

- **Reason:** `ai/config.py` (`AISettings`) and `backend/core/config.py` (`Settings`) duplicate overlapping fields (LLM, knowledge cap, history limit, etc.); two sources of truth.
- **Alternatives:** keep two modules with a shared base; or move all settings into `backend/` and have `ai/` receive them as args (current rule 12.2 already says `ai/` knows nothing about HTTP/config except via args — but `ai/` currently reads `ai_settings` directly).
- **Impact:** SID 12.2 wording change: allow `ai/` to import the shared settings leaf module (the only permitted cross-layer import). Temporary re-export shims in `ai/config.py` and `backend/core/config.py` for one commit, then deleted.
- **Risk:** medium (touches every test that constructs settings).

### B4. `.env.example` reconciliation

Already aligned: 26 variables = 26 `AISettings` fields + `AGENT_MODE` (added by origin). Group and comment each variable per the settings module sections. No variable added or removed.

## C. Data verification results

| # | Check | Result | Numbers |
|---|---|---|---|
| 1 | Local DB vs source | **Pass** | 197 products, 229 variants, 10 categories, 37 brands; `brand_norm` filled for all; placeholders 0; sample markers 0; `check_data` exit 0; missing fields: price 1 (PROD-118, expected), ingredients 229 (store does not publish), others as reported |
| 2 | Policies & FAQs | **Pass** | 2 policies, 14 FAQs; context 8303 / 10000 chars |
| 3 | Import idempotent | **Pass** | first {197, 229, 2, 14} == second {197, 229, 2, 14}; no duplicates |
| 4 | Tracked in Git | **Pass** | `git ls-files Data/` lists only `Data/source/` and `Data/clean/` (5 files); nothing from `private/`, `work/`, `archive/` |
| 5 | Pushed to remote | **Pass** | `git fetch` OK; `git ls-tree -r origin/main -- Data/` identical; `git diff origin/main -- Data/` empty; no local commits ahead of origin |
| 6 | Works from remote clone | **Pass** | fresh clone + venv + install + migrate + seed OK; `test_real_source` 4 passed; search regression 36 passed; whey query 25 (no beef/casein-only); brand query "red rex" 17 |
| 7 | Remote visibility | **Could not verify** | `gh` not logged in; unauthenticated API returns 404 (consistent with private) |
| 8 | Secrets scan | **Pass** | 0 findings over tracked files |

## Proposed actions (summary)

| Path | Why | Risk | Tests affected | Action |
|---|---|---|---|---|
| `Data/work/gemini_runner_block.py` | stale duplicate of `ai/agent.py` | low | none | delete |
| `frontend/src/lib/preview-import.ts` exports (`PREVIEW_ROW_LIMIT`, `parseProductRows`) | unused (knip) | low (uncertain) | none | keep (defer) |
| `frontend/src/components/icons.tsx` (`SparkIcon`) | unused (knip) | low | none | keep (defer) |
| `ai/evals/run.py` vs `ai/funnel.py` (`FunnelTurn`) | duplicated | medium (uncertain) | evals | defer |
| `ai/agent.py`, `product_importer.py`, `funnel.py`, `products.py`, `output_guard.py`, `prompts.py`, `service.py`, `check_data.py`, `evals/run.py`, `demo-data.ts` | >400 lines | medium | import paths | split (proposed, pending approval) |
| `ai/config.py` + `backend/core/config.py` | duplicate settings | medium | all settings tests | merge into shared module (pending approval) |
| `README.md`, `AGENTS.md`, SID | doc drift (F-21) | low | none | doc-sync pass (Step 2) |
| `.env.example` | already aligned | low | none | group + comment (Step 2) |

## Stop

Step 1 is complete. Awaiting approval of the plan (which items to apply, and whether to split/refactor now or defer) before Step 2.
