# Cleanup Plan — Part 2, Step 1 (read-only inventory)

Status: **proposal only**. Nothing in this document has been deleted or moved.
Scope: keep the top-level split `ai/`, `database/`, `backend/`, `frontend/`; do not restructure packages.
Baseline: `main` at `c9aa56b` plus the uncommitted `ai/prompts.py` change and the untracked `Docs/audit/` reports.

Method: `git ls-files`, AST/static import analysis, ripgrep, `pytest --collect-only`, and direct file reads. `vulture` is **not installed**, so dead-code results are static-search results and are marked "uncertain" where appropriate. No database or provider calls were made for this inventory.

---

## 1. Size map

### 1.1 Package summary

| Package | Text files | Lines | Python | TS/TSX |
|---|---:|---:|---:|---:|
| `ai` | 44 | 11,424 | 42 (27 non-test, 15 test) | 0 |
| `backend` | 57 | 7,517 | 56 (40 non-test, 16 test) | 0 |
| `database` | 35 | 3,724 | 30 (22 non-test, 8 test) | 0 |
| `frontend` | 37 | 11,735 | 0 | 31 |
| `Docs` | 2 | 1,157 | 0 | 0 |
| root | 6 | 226 | 1 | 0 |
| **total tracked text** | **181** | **35,783** | | |

Tracked files in total (including images, lockfile, etc.): **195**.

### 1.2 The 15 largest source/document files

`frontend/package-lock.json` (6,902 lines) is generated and excluded from this table.

| Lines | File |
|---:|---|
| 1,152 | `backend/ingestion/product_importer.py` |
| 1,128 | `ai/agent.py` |
| 1,027 | `ai/funnel.py` |
| 954 | `Docs/AI_Sales_Customer_Operations_Agent_SID.md` |
| 922 | `frontend/src/lib/demo-data.ts` |
| 878 | `ai/evals/run.py` |
| 746 | `ai/tests/test_tools.py` |
| 720 | `database/search/products.py` |
| 590 | `ai/output_guard.py` |
| 538 | `ai/model_check.py` |
| 531 | `ai/evals/cases.yaml` |
| 474 | `backend/tests/test_worker.py` |
| 452 | `ai/tests/test_service.py` |
| 450 | `ai/tests/test_funnel.py` |
| 410 | `backend/tests/test_product_importer.py` |

### 1.3 Files over about 400 lines

Everything in the table above, plus:

| Lines | File |
|---:|---|
| 402 | `frontend/src/components/Playground.tsx` |
| 6,902 | `frontend/package-lock.json` (generated; not a cleanup target) |

### 1.4 Modules per package

| Package | Non-test modules | Test modules |
|---|---:|---:|
| `ai` | 27 | 15 |
| `backend` | 40 | 16 |
| `database` | 22 | 8 |
| `frontend` | 31 TS/TSX | 0 |

Full per-file line counts are in Appendix A.

---

## 2. One customer message's path

### 2.1 Current reality (important)

There is **no production enqueue step today**. `backend/api/conversations.py::create_message` (line 208) saves a `Message` and returns; it does not create an `AiJob`. Only tests create jobs directly (for example `backend/tests/test_worker.py:58`). A real website or WhatsApp message therefore stops at persistence until Phase 5/6 adds the adapter and the same-transaction enqueue required by SID 3.3 step 3 and 4.4 rule 1.

That is a **feature gap, not a cleanup item**. It is listed here so the path below is not mistaken for a complete production path.

### 2.2 Path when a job exists

| Step | File / function | What it does |
|---|---|---|
| 1. Inbound message | `backend/api/conversations.py::create_message` | Validates the conversation, stores the message, sets delivery status. **No job enqueue.** |
| 2. Queue take | `backend/conversations/jobs.py::take_next_job` | Takes the oldest pending job and coalesces same-conversation jobs. |
| 3. Worker batch | `backend/conversations/worker.py::process_batch` | Loads the conversation, saved funnel state, knowledge, and history; calls `generate_reply`; then re-reads state and persists. |
| 3a. State read | `worker.py::_stored_funnel_state` | Parses `conversations.funnel_state`, falling back to a fresh state. |
| 3b. Knowledge | `worker.py::load_knowledge` | Reads active `StorePolicy` and `Faq` rows. |
| 3c. History | `worker.py::_history` | Reads the last `HISTORY_MESSAGE_LIMIT` messages. |
| 4. AI entry | `ai/service.py::generate_reply` | The only stable AI interface. Pure with respect to conversation state. |
| 4a. Newest message | `ai/service.py::_latest_customer` | Finds the newest customer message. |
| 4b. Pre-router | `ai/pre_router.py::route` → `load_rules`, `_matches` | Hard handoffs: human request, unsupported message, health-sensitive list. |
| 4c. Language | `ai/language.py::detect_language` via `service._reply_language` | Picks reply language; a bare number keeps the previous language. |
| 4d. Funnel | `ai/funnel.py::resolve` → `_is_start_over`, `_needs_llm`, stage handler | Deterministic catalog facts or `None` to defer to the model. |
| 4e. Funnel stages | `_discover`, `_category_stage`, `_brand_stage`, `_product_stage`, `_details_stage` | Stage logic; calls `_ask_budget`, `_match_brand`, `_match_product_exact`, `parse_budget`, `select_option`, `_option`, `_prices_for`. |
| 4f. Funnel templates | `ai/render.py::discover_question`, `budget_question`, `brand_list`, `product_list`, `variant_list`, `details_reply`, `not_found`, `start_over`, `reset_for_language` | Arabic/English plain-text fact templates. |
| 4g. Funnel queries | `database/search/products.py::list_categories`, `list_brands`, `list_products`, `search_products`, `get_product`, `get_variants`, `get_details` | SQL catalog reads. |
| 4h. Sanitizer (funnel facts) | `ai/text.py::sanitize_markdown` | Turns funnel text into chat-safe plain text. |
| 4i. Prompt assembly | `ai/prompts.py::build_knowledge_context`, `build_funnel_summary`, `build_messages` | System prompt, policies/FAQs, funnel summary, funnel facts, history. |
| 4j. Runner | `ai/agent.py::build_runner` → `OpenRouterRunner.run` or `GeminiRunner.run` (both use `_ToolLoop` helpers) | Provider call, tool loop, daily cap. |
| 4k. Fallback | `ai/agent.py::FallbackRunner.run` | One fallback attempt for the configured error classes. |
| 4l. Tools | `ai/tools/registry.py::execute_tool` → `find_products`, `list_brands`, `list_products`, `get_variants`, `get_details`, `compare_variants`, `human_handoff` | Model tool calls; each validates arguments and reads `database/`. |
| 4m. Tool payloads | `ai/tools/payloads.py` | Compact JSON payloads; prices become `PriceValue`. |
| 4n. Sanitizer (model text) | `ai/text.py::sanitize_markdown` | Same sanitizer on the model reply. |
| 4o. Output guard | `ai/output_guard.py::check_reply` → `required_facts`, `_claims`, `_grounded`, `_facts_preserved`, `_medical_claim` | Blocks ungrounded prices, dropped funnel facts, and medical claims. |
| 5. Result | `ai/contract.py::GenerateReplyResult` | `action`, `text`, `language`, `handoff_reason`, `blocked_reason`, `error_kind`, `stage`, `llm_called`, tool calls, model, tokens, fallback metadata, new funnel state. |
| 6. Persist | `worker.py::_run_status`, `_run_metadata`, `_write_run`; `Message`, `AiRun`, `HandoffEvent` | Writes the reply, run row, and handoff event; marks jobs. |
| 6a. Handoff | `backend/conversations/handoff.py::build_handoff_event` → `priority_for_reason` | Sets reason and priority. |
| 6b. Delivery status | `backend/conversations/delivery.py::stored_message_status` | Website `sent`, WhatsApp `queued`. |

### 2.3 Overlapping or duplicate layers

| ID | Overlap | Where | Why it matters |
|---|---|---|---|
| O-1 | Pre-router rules vs funnel bypass list | `ai/pre_router.py::route` / `ai/rules.yaml` vs `ai/funnel.py::_needs_llm`, `POLICY_WORDS`, `LLM_HINTS` | Two different rule sets decide whether the LLM is needed. A phrase can be handled by one and ignored by the other. |
| O-2 | Funnel facts vs prompt facts block vs guard facts parser | `ai/render.py` → `ai/service.py` `facts` → `ai/prompts.py::FUNNEL_FACTS_BLOCK` → `ai/output_guard.py::required_facts` | The same catalog line is produced, re-wrapped, and re-parsed by three modules. Format changes must be made in all three. |
| O-3 | Sanitizer twice | `ai/service.py` on funnel facts and on model text | Same function, two call sites; intentional but easy to forget the first one. |
| O-4 | Language detection repeated | `pre_router.route`, `service._reply_language`, `funnel.resolve` return language, `service` re-detects when no funnel turn | Four decision points for one reply language. |
| O-5 | State machine bypassed | `backend/conversations/state_machine.py::transition` vs direct `conversation.status = ...` in `backend/api/conversations.py` (lines 225, 270, 298, 326), `worker.py` (259), `auto_resolve.py` (45) | `transition()` is fully tested but never called in production. The real rules live in the call sites. |
| O-6 | Price/budget parsers | `ai/funnel.py::parse_budget`, `database/search/products.py::parse_budget`, `ai/output_guard.py::_normalize_amount`, `backend/ingestion/prices.py::parse_price` | Four parsers with overlapping Arabic-digit/separator handling and different error behaviour. |
| O-7 | Demo data vs API data | `frontend/src/lib/demo-data.ts`, `demo-context.tsx` vs `frontend/src/lib/api.ts`, `InboxView` | Inbox is API-backed; Products, Analytics, DashboardShell, Widget, and DemoStore are demo-backed. Two data models in one UI. |
| O-8 | Message loading duplicated | `worker.py::_history` vs `jobs.py::get_conversation_and_messages` | Two ways to load a conversation and its messages; only the first is used. |
| O-9 | Text sources for customer replies | `ai/render.py`, `ai/rules.yaml::replies`, `ai/prompts.py` lead-ins | Three places that write customer-facing prose. |

---

## 3. Dead or unused code

Legend: **Action** is one of `delete`, `merge`, `keep`, `defer to Part 6/7`.

| ID | Path | Why it is a problem | Risk | Tests affected | Action |
|---|---|---|---|---|---|
| D-01 | `backend/ingestion/readers.py` (84 lines) | Never imported. `knowledge_importer` has its own `_read_json`; `product_importer` uses `openpyxl` directly. | Low | None | **delete** |
| D-02 | `backend/schemas/conversations.py::HandoffEventResponse` (lines 102–115) | Defined but never used by a route or response model. | Low | None | **delete** |
| D-03 | `backend/schemas/conversations.py::HumanReplyCreate` (line 129) and its unused import in `backend/api/conversations.py:26` | Imported but never referenced; the API accepts `MessageCreate` for human replies. | Low | None | **delete** |
| D-04 | `backend/conversations/state_machine.py::transition` (175-line module) | Production bypasses it and writes statuses directly. It is a tested specification, not live logic. Deleting it would remove the only executable description of SID 4.2. | Medium | `backend/tests/test_state_machine.py` (14) | **keep** for now; decide in a behaviour part, not this cleanup |
| D-05 | `backend/conversations/jobs.py::complete_jobs`, `fail_jobs`, `get_conversation_and_messages` | Exported and tested, but the worker writes job status inline and uses its own history loader. | Low–medium | `backend/tests/test_jobs.py` (8 total for the module) | **merge** into the worker, or keep if Phase 5/6 will use them; mark uncertain |
| D-06 | `backend/conversations/dedupe.py::is_duplicate`, `backend/conversations/auto_resolve.py::resolve_inactive` | No production caller and no direct test. Both are Phase 5/6 helpers. `is_duplicate` also ignores its `channel` argument. | Medium | None directly; `test_state_machine` only covers the event | **keep / defer**; do not delete before the channel work |
| D-07 | `backend/channels/__init__.py` (1 line) | Empty placeholder package; no adapters yet. | Low | None | **keep** for Phase 5/6, or delete with the doc update; uncertain |
| D-08 | `backend/scripts/prepare_knowledge_source.py` (112 lines) | One-time flattener. Its default source `Data/source/ZeroFat_Policies.json` does not exist in the current layout; the real raw file is `Data/private/source/raw_policies.json`. | Low | None | **delete** (the source is already flattened) |
| D-09 | `backend/scripts/import_products.py` (104), `backend/scripts/import_knowledge.py` (95) | Redundant with `seed_data`, which calls the same importer functions. They still work but add two entry points to maintain. | Low | None (scripts are not imported by tests) | **merge** into `seed_data` flags, or keep as documented thin wrappers; uncertain |
| D-10 | `backend/ingestion/anonymizer.py` (325), `backend/scripts/anonymize_knowledge.py` (177), `MASK_STORE_IDENTITY` | Optional legacy utility. SID line 421 explicitly says it stays as an optional utility; the normal import never calls it. | Medium | `backend/tests/test_anonymizer.py` (10) + `test_product_importer.py::test_identity_masking` (1) | **keep** (SID-sanctioned). Delete only with a SID change and the 11 tests. |
| D-11 | `backend/ingestion/product_mapping.yaml` (59 lines) | No code reads it. It describes an older File A/File B import decision. | Low | None | **delete** |
| D-12 | `frontend/public/file.svg`, `globe.svg`, `next.svg`, `vercel.svg`, `window.svg` | Default `create-next-app` assets; no reference in `src/` or CSS. | Low | None (frontend build only) | **delete** |
| D-13 | `frontend/README.md` (36 lines) | Boilerplate `create-next-app` text; it describes a `app/page.tsx` that does not exist and fonts that are not used. | Low | None | **delete** or replace with a short frontend note |
| D-14 | `frontend/src/lib/demo-data.ts` (922), `demo-context.tsx` (168), `DemoStoreView.tsx`, `WidgetChat.tsx::demoReply`, `AnalyticsView` demo snapshots, `ProductsView` demo products, `DashboardShell` `demoUser`/`demoStore` | Synthetic demo UI layer. It never reaches the database, but it keeps a second product/conversation model alive. | Medium (UI breaks if removed now) | No frontend unit tests; `npm run build` is the check | **defer to Part 7** (Products/Analytics) and Phase 5/8 (widget/demo store) |
| D-15 | `tests/` directory (absent) | README, AGENTS, SID 12.1, and `pytest.ini` refer to it; it does not exist. `pytest` currently tolerates the missing path. | Low | None | **merge** (remove from `pytest.ini` and docs) |
| D-16 | `Sales/` (empty directory on disk) | Empty, untracked, not referenced. | Low | None | **delete** (local directory) |
| D-17 | `Data/archive/` (absent) | README line 20 lists it; it does not exist. `Data/private/archive/` does exist and is the real archive. | Low | `test_privacy.py` checks the ignore rule, not the folder | **merge** (fix README) |
| D-18 | `ai/evals/cases.yaml` stale `expected_llm_called: false` cases | Audit F-09: 16 of 34 cases still encode the old deterministic-only design. They are not "dead code" but they are stale test data. | Medium | `ai/tests/test_evals.py` (14) | **defer to Part 6/7** (the agent-led redesign changes the expectations) |

### 3.1 Items explicitly checked and **not** found

- `seed_demo_data`: no such function or script.
- `Data/demo/`: no such directory.
- `tests/test_real_source.py`: referenced by AGENTS line 12, but the file does not exist.
- `pending_offer`, `lead_in`, `intent_gate`: no matches in the current tree.
- `ai-sales-support-agent.zip`: not present at the repository root at inventory time.
- Tracked compiled files or caches: none; `__pycache__/`, `.pytest_cache/`, `.next/`, `*.tsbuildinfo`, `next-env.d.ts`, and `database/storage/*` are all ignored.

---

## 4. Unused configuration

### 4.1 Counts

- `.env.example`: **32** variables.
- Settings fields: **26** (`AISettings` 14 + `Settings` 12).
- Code-read values: **26 fields + `MASK_STORE_IDENTITY` (read directly with `os.environ`) = 27**.
- Therefore: **6 variables are unread**, **1 read value is missing from `.env.example`**, and 25 fields are covered normally.

### 4.2 Variables in `.env.example` that no code reads

| ID | Variable | Why | Risk | Tests | Action |
|---|---|---|---|---|---|
| C-01 | `BACKEND_BASE_URL` | No reference outside `.env.example` and SID Phase 6. | Low | None | **delete from `.env.example` now**, re-add in Phase 6; or keep as a commented Phase 6 placeholder. Recommend delete to satisfy "exactly what the code reads". |
| C-02 | `WHATSAPP_ACCESS_TOKEN` | Same; Phase 6 only. | Low | None | same as C-01 |
| C-03 | `WHATSAPP_PHONE_NUMBER_ID` | Same. | Low | None | same |
| C-04 | `WHATSAPP_BUSINESS_ACCOUNT_ID` | Same. | Low | None | same |
| C-05 | `WHATSAPP_VERIFY_TOKEN` | Same. | Low | None | same |
| C-06 | `WHATSAPP_APP_SECRET` | Same. | Low | None | same |

### 4.3 Variables the code reads that are missing from `.env.example`

| ID | Variable | Where read | Why | Risk | Tests | Action |
|---|---|---|---|---|---|---|
| C-07 | `SEED_OWNER_NAME` | `backend/scripts/seed_owner.py:44`, `Settings.seed_owner_name` | Optional display name; defaults to `Owner`. | Low | `backend/tests/test_seed_owner.py` (5) | **merge** (add to `.env.example` with a comment) |

### 4.4 Variables that are read but only gate readiness, not behaviour

| ID | Variable | Reality | Risk | Tests | Action |
|---|---|---|---|---|---|
| C-08 | `AUTO_RESOLVE_HOURS` | Checked by `missing_worker_settings`; `resolve_inactive` is never scheduled. | Medium | `test_worker` readiness tests | **keep**; wire the auto-resolve job in the behaviour part, or document as not yet active |
| C-09 | `REOPEN_WINDOW_HOURS` | Checked for readiness; no reopen logic reads it. | Medium | readiness tests | **keep**; same |
| C-10 | `BUSINESS_HOURS_TEXT` | Checked for readiness; no handoff message is composed from it. | Medium | readiness tests | **keep**; same |
| C-11 | `MASK_STORE_IDENTITY` | Read directly by `product_importer.py:539`, not through `Settings`. | Low | `test_product_importer.py::test_identity_masking` | **keep** if the anonymizer stays; otherwise **delete** with D-10 |

### 4.5 Doc/config drift

- SID 12.5 lists Phase 5 `CHAT_*` variables that `.env.example` does not contain (and no code reads). This is consistent with Phase 5 not being built; update SID or leave the phase block.
- SID 12.5 does not list `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL`, or `LLM_STARTUP_CHECK`, which Part 1 added to the code, README, and `.env.example`. **Merge** into SID.
- SID 12.5 does not list `SEED_OWNER_NAME`. **Merge**.
- `.env.example` has no one-line comment for several variables; Step 2 will add one per line.

---

## 5. Unused dependencies

### 5.1 Python

| ID | Dependency | Status | Risk | Tests | Action |
|---|---|---|---|---|---|
| P-01 | `httpx==0.28.1` | Imported by runtime modules `ai/agent.py` and `ai/model_check.py`, but pinned only in `requirements-dev.txt`. A fresh `pip install -r requirements.txt` would not install it. | Low | All agent/fallback/model-check tests | **merge**: move `httpx` to `requirements.txt`; keep it available to tests |
| P-02 | `pydantic` | Imported directly (`backend/schemas`, `ai/contract`, etc.) but only pinned transitively through `pydantic-settings`. | Low | None specific | **keep**; optionally pin `pydantic==2.14.3` explicitly |
| P-03 | `fastapi`, `uvicorn`, `sqlalchemy`, `alembic`, `pydantic-settings`, `openpyxl`, `pyyaml`, `argon2-cffi` | All used by runtime code. | — | — | **keep** |
| P-04 | `pytest`, `httpx` (dev) | `pytest` used; `httpx` also runtime. | — | — | **keep** (after P-01, it may remain as a dev pin or be removed as redundant) |

No Python dependency is entirely unused.

### 5.2 Frontend

| ID | Dependency | Status | Risk | Tests | Action |
|---|---|---|---|---|---|
| P-05 | `next`, `react`, `react-dom`, `read-excel-file` | All used. `read-excel-file/browser` is dynamically imported by `preview-import.ts`. | — | `npm run build` | **keep** |
| P-06 | `@tailwindcss/turbopack`, `tailwindcss`, `eslint`, `eslint-config-next`, `typescript`, `@types/node`, `@types/react`, `@types/react-dom` | All used by `next.config.ts`, CSS, ESLint config, or TypeScript. | — | `npm run build` | **keep** |

No frontend dependency is unused.

---

## 6. Leftovers from changed decisions

| ID | Item | Why it is a problem | Risk | Tests | Action |
|---|---|---|---|---|---|
| L-01 | AGENTS.md lines 10–12, 40–41, 45, 56 | Says `Data/source/` and `Data/clean/` are tracked and `tests/test_real_source.py` exists. Reality: all `Data/` is ignored; the real dataset is `Data/private/`; the test does not exist. | Low | `test_privacy.py` already asserts the real ignore rules | **merge** (rewrite the data/index/commands sections) |
| L-02 | README lines 20, 116, 118 | Lists absent `Data/archive/` and `tests/`; says "only `GET /api/health` is wired" although auth, conversations, and dev APIs are wired; says all dashboard screens use demo data although Inbox is API-backed. | Low | None | **merge** |
| L-03 | SID lines 591, 619, 789, 711–724 | Structure lists `tests/` and `backend/channels/` as if populated; Phase 3 acceptance still says `llm_called=false`; env block lacks fallback/startup/seed-owner-name and lists Phase 5 vars. | Low | None | **merge** (targeted edits only) |
| L-04 | `backend/scripts/seed_data.py` lines 31–35; `import_products.py` 26–28; `import_knowledge.py` 27–28 | Defaults point to legacy `Data/source/` and `Data/clean/`. Real files are `Data/private/source/` and `Data/private/clean/`. SID Phase 1 line 764 already says `Data/private/source/`. | Low | No script tests; importer tests use temp paths | **merge** (update defaults; keep CLI overrides) |
| L-05 | `backend/scripts/prepare_knowledge_source.py` defaults | Source `Data/source/ZeroFat_Policies.json` does not exist; output paths are legacy. | Low | None | **delete** (D-08) |
| L-06 | `backend/ingestion/anonymizer.py`, `MASK_STORE_IDENTITY` | Optional legacy path kept by SID line 421; the normal import never calls it. | Medium | 11 tests | **keep** (D-10) |
| L-07 | Frontend demo-data paths | Synthetic UI data, never loaded into the DB. It is explicitly labelled and used by Products/Analytics/Widget/DemoStore. | Medium | Frontend build | **defer to Part 7** (and Phase 5/8 for widget/demo store) |
| L-08 | `Sales/` empty directory | Empty and unreferenced. | Low | None | **delete** (local) |
| L-09 | `Data/archive/` absent | README references it. | Low | None | **merge** (doc fix) |
| L-10 | `tests/` absent | Docs and `pytest.ini` reference it. | Low | None | **merge** (remove from `testpaths` and docs) |
| L-11 | `backend/channels/` empty package | Placeholder for Phase 5/6. | Low | None | **keep** or delete with doc note; uncertain |
| L-12 | `frontend/README.md` boilerplate | Describes a page/font setup that does not exist. | Low | None | **delete** or replace |
| L-13 | `ai/evals/cases.yaml` stale `llm_called` expectations | Audit F-09; contradicts the current "funnel facts + agent writes" design. | Medium | `test_evals` | **defer to Part 6/7** |
| L-14 | `Docs/audit/` | New untracked audit reports and this plan. Decide whether to commit them or keep them local. | Low | None | **keep** until you decide; do not stage by default |
| L-15 | Ignored local scratch: `Data/work/*`, `Data/private/*`, `database/storage/*`, `__pycache__`, `.pytest_cache`, `.next`, `*.tsbuildinfo`, `next-env.d.ts` | Not tracked; no repository action needed. `Data/work` contains dozens of one-off diagnostics. | Low | None | **keep ignored**; optionally clean locally, but do not stage |

### 6.1 Compiled files, caches, and the zip

- No compiled file is tracked.
- `database/storage/app.db`, `app.db-shm`, `app.db-wal`, and `Data/private/backup/*.bak` exist locally and are ignored. Keep them local; never stage.
- `ai-sales-support-agent.zip` is not present at the root. If it reappears, keep it untracked.

---

## 7. Duplicated logic

| ID | Duplication | Where | Why it matters | Risk | Tests affected | Action |
|---|---|---|---|---|---|---|
| U-01 | `utcnow()` implemented three times | `backend/conversations/auto_resolve.py:17`, `backend/conversations/jobs.py:35`, `database/models/base.py:14` | Three identical functions; a timezone fix must be applied three times. | Low | `test_jobs`, `test_worker`, `test_models` | **merge** into `database.models.base.utcnow` |
| U-02 | Budget/price parsing | `ai/funnel.py::parse_budget`, `database/search/products.py::parse_budget`, `ai/output_guard.py::_normalize_amount`, `backend/ingestion/prices.py::parse_price` | Four parsers; different rules for commas, Arabic digits, ranges, and errors. | Medium | `test_prices`, `test_output_guard`, `test_funnel`, `test_search`, `test_tools` | **merge** the shared numeric normalization; keep the purpose-specific validation |
| U-03 | State transitions | `state_machine.transition` vs direct assignments in `api/conversations.py`, `worker.py`, `auto_resolve.py` | The tested rules and the real rules can drift. | Medium–high | `test_state_machine` (14), `test_worker` | **keep** for now; **defer** wiring to a behaviour part (do not delete the specification) |
| U-04 | Conversation/message loading | `worker.py::_history` vs `jobs.py::get_conversation_and_messages` | Two loaders; only one is used. | Low | `test_jobs`, `test_worker` | **merge** into one helper |
| U-05 | Pre-router rules vs funnel bypass list | `ai/pre_router.py` + `ai/rules.yaml` vs `ai/funnel.py::_needs_llm` / `POLICY_WORDS` / `LLM_HINTS` | Two intent gates; phrases can drift. | Medium | `test_pre_router`, `test_funnel`, `test_service` | **defer to Part 6/7** (the agent-led redesign replaces the intent gate) |
| U-06 | Funnel templates vs prompt facts vs guard facts parser | `ai/render.py`, `ai/prompts.py::FUNNEL_FACTS_BLOCK`, `ai/output_guard.py::required_facts` | Same catalog line in three formats. | Medium | `test_render`, `test_prompts`, `test_output_guard`, `test_service` | **defer to Part 6/7** (funnel facts block and lead-in templates are redesign targets) |
| U-07 | Customer-facing text sources | `ai/render.py`, `ai/rules.yaml::replies`, `ai/prompts.py` | Three places write prose. | Medium | `test_render`, `test_pre_router`, `test_prompts` | **defer to Part 6/7** |
| U-08 | Demo data vs API data | `frontend/src/lib/demo-data.ts` + `demo-context.tsx` vs `api.ts` + `InboxView` | Two data models; UI behaviour differs by screen. | Medium | Frontend build | **defer to Part 7** |

### 7.1 Not a cleanup item, but noted

- `ai/service.py:219` passes the pre-turn `state` to `build_funnel_summary` while `facts` come from the post-turn `turn.state` (audit F-14). This is a behaviour bug, not a cleanup. Do not change it in Part 2.
- `is_duplicate` ignores the `channel` argument (U-06/Phase 5/6). Behaviour fix, not cleanup.

---

## 8. Candidates to simplify

| ID | Candidate | Proposal | Risk | Tests affected | Action |
|---|---|---|---|---|---|
| S-01 | Settings spread over two `BaseSettings` classes, 26 fields, plus four duplicate requirement tuples in `runtime.py` and two missing-list helpers in `agent.py` | Create **one** root `settings.py` with grouped sections (Core, Ingestion, Conversations, LLM providers, Fallback, WhatsApp Phase 6). Keep one `missing_settings()` helper. Update imports in `ai/`, `backend/`, scripts, and tests. | Medium | `test_worker`, `test_startup_llm`, `test_dev_api`, `test_agent*`, `test_fallback`, `test_model_check`, `test_seed_owner` | **merge** |
| S-02 | `ai/agent.py` (1,128 lines) holds both provider loops, the fallback wrapper, limiter, and error types | Split into `ai/providers/openrouter.py`, `ai/providers/gemini.py`, `ai/fallback.py`, keep `ai/agent.py` as the facade. | Medium | `test_agent`, `test_agent_gemini`, `test_fallback` | **defer** (large mechanical move; not needed for the cleanup goal) |
| S-03 | `ai/funnel.py` (1,027 lines) with inline Arabic/English word lists | Move the word lists to `ai/funnel_rules.yaml` (like `pre_router`), keep the stage logic. | Medium | `test_funnel` | **defer to Part 6/7** (funnel redesign) |
| S-04 | `ai/output_guard.py` (590 lines) parses the funnel facts format | Replace `required_facts` parsing with structured fact objects passed from the funnel. | Medium | `test_output_guard`, `test_service` | **defer to Part 6/7** (facts block redesign) |
| S-05 | Frontend demo-data layer (922 lines) | Replace Products/Analytics/DashboardShell with API data; keep the demo store/widget until Phase 5/8. | Medium | Frontend build | **defer to Part 7** |
| S-06 | Eight `backend/scripts/*` entry points | Keep `seed_data`, `seed_owner`, `check_llm`, `scan_secrets`; merge `import_products`/`import_knowledge` into `seed_data` flags; delete `prepare_knowledge_source`; keep `anonymize_knowledge` only if D-10 stays. | Low | None | **merge/delete** as listed |
| S-07 | `ai/evals/cases.yaml` (531 lines) stale expectations | Rebuild expectations for the current design, or leave until the agent redesign. | Medium | `test_evals` | **defer to Part 6/7** |
| S-08 | `pytest.ini` `testpaths` includes missing `tests` | Remove `tests`; update README/SID/AGENTS. | Low | Collection only | **merge** |

### 8.1 Settings consolidation — architectural note (required by AGENTS rule 6)

- **Reason:** settings are split across `ai/config.py` and `backend/core/config.py`, and the same "is it configured?" logic is repeated in `backend/conversations/runtime.py`, `ai/agent.py`, and `.env.example`. This caused the `SEED_OWNER_NAME` drift and the `httpx` pin drift.
- **Alternatives:**
  1. Keep two classes and add a shared base class — smallest change, but still two files and two import paths.
  2. Put all settings in `database/` — technically allowed by the boundary test, but wrong responsibility.
  3. Add a neutral root `settings.py` (recommended). `ai/` and `backend/` both import it; it imports only `pydantic-settings` and stdlib.
- **Impact:** one new root module, one SID rule clarification (allow a shared leaf settings module), and import updates in both packages. The boundary test still passes because `ai/` still does not import `backend/` and `database/` still imports neither.
- **Migration:** keep `ai/config.py` and `backend/core/config.py` as thin re-export shims for one commit so tests can be updated incrementally; delete the shims once all imports point at the root module. Do not leave both long-term.

---

## 9. Deferred to Part 6/7 (do not delete now)

These are redesign targets, not cleanup targets:

- Pre-router intent gate and the funnel `_needs_llm` / `POLICY_WORDS` / `LLM_HINTS` bypass list (U-05).
- Funnel facts block, `build_funnel_summary`, `funnel_facts`, and the render → prompt → guard fact pipeline (U-06).
- Lead-in/reply templates in `ai/render.py`, `ai/rules.yaml::replies`, and `ai/prompts.py` (U-07).
- `ai/output_guard.py::required_facts` parsing of the funnel facts format (S-04).
- `ai/funnel.py` word lists (S-03).
- `ai/evals/cases.yaml` stale expectations (L-13 / S-07).
- Frontend demo-data layer for Products/Analytics/DashboardShell (L-07 / S-05).
- `pending_offer`: not present in the current tree; if the redesign introduces it, it belongs to Part 6/7.

---

## 10. Proposed execution order for Step 2 (after approval)

1. **Docs truth pass (L-01–L-03, L-08–L-10, S-08):** fix AGENTS/README/SID and `pytest.ini`; no code behaviour.
2. **Dead-file removal (D-01, D-02, D-03, D-08, D-11, D-12, D-13):** no test deletions.
3. **Scripts/layout (L-04, S-06):** update `seed_data`/`import_*` defaults to `Data/private/`; decide on `import_*` merge.
4. **Dependencies (P-01, P-02):** move `httpx` to runtime; optionally pin `pydantic`.
5. **Settings consolidation (S-01):** one root module, grouped sections, one `missing_settings()`, `.env.example` pruned to exactly what code reads with one-line comments.
6. **Small dedupe (U-01, U-04):** `utcnow`, one message loader.
7. **Keep/defer the rest:** do not touch U-02, U-03, U-05–U-08, D-04–D-07, D-10, D-14, L-06, L-13.
8. **Verify:** `pytest`, boundary test, `npm run build`, secrets scan, `git status`.

### 10.1 Expected before/after (projection; actuals after Step 2)

| Metric | Before | After approved deletions/merges | Notes |
|---|---:|---:|---|
| Tracked files | 195 | ≈185–187 | Delete 5 SVGs + `readers.py` + `prepare_knowledge_source.py` + `product_mapping.yaml` + `frontend/README.md`; optional 2 import scripts |
| Tracked text files | 181 | ≈171–173 | same |
| Tracked text lines | 35,783 | ≈35,250–35,350 | same |
| Python non-test modules | 27 + 40 + 22 = 89 | ≈85–87 | `backend` loses `readers.py`, `prepare_knowledge_source.py`, optional import scripts |
| Frontend modules | 31 | 31 | SVGs/README are not modules |
| Settings fields | 26 | 26–27 | Add `mask_store_identity` only if D-10 stays |
| `.env.example` variables | 32 | 27 | Remove 6 unread Phase 6 vars; add `SEED_OWNER_NAME` |
| Python dependency pins | 10 (8 runtime + 2 dev) | 10–11 | Move `httpx`; optional `pydantic` pin |
| Frontend dependency pins | 12 (4 + 8) | 12 | No unused dependency found |
| Tests | 448 | 448 | No test deletions unless D-10 (anonymizer) is removed: then 437 |

---

## 11. Approval checklist

Reply with the IDs you want **removed from the plan** (or "approve all except …").

**Recommended for Step 2 (low risk):**
- Docs: L-01, L-02, L-03, L-08, L-09, L-10, S-08.
- Dead files: D-01, D-02, D-03, D-08, D-11, D-12, D-13.
- Scripts/layout: L-04, S-06 (delete `prepare`, update defaults; keep `import_*` unless you want them merged).
- Dependencies: P-01 (move `httpx`), P-02 (optional pin).
- Dedupe: U-01, U-04.
- Config: C-01–C-07 (remove unread Phase 6 vars, add `SEED_OWNER_NAME`).

**Recommended to keep / defer (do not delete now):**
- D-04 state machine, D-05/D-06 queue helpers, D-07 channels package.
- D-10 anonymizer + `MASK_STORE_IDENTITY` (SID line 421).
- D-14 frontend demo data (Part 7).
- L-06, L-13, U-02, U-03, U-05–U-08, S-02–S-05, S-07.

**Needs your explicit decision:**
- D-09: merge `import_products`/`import_knowledge` into `seed_data`, or keep them.
- D-10: keep the optional anonymizer (SID says keep) or delete it and its 11 tests.
- S-01: approve the root `settings.py` consolidation and the SID 12.2 wording change.
- L-14: commit `Docs/audit/` (including this plan) or keep it local.

---

## 12. Execution record (Part 2, Step 2)

Approved and applied: L-02, L-03, L-08, L-09, L-10, S-08; D-01, D-02, D-03, D-08, D-11, D-12, D-13, D-15, D-16, D-17; C-01–C-07; P-01, P-02; U-01, U-04; L-04; S-06 (delete `prepare_knowledge_source.py` only).

Overrides and holds:
- **D-10 deleted** (the plan recommended keeping it). The anonymizer, `scripts/anonymize_knowledge.py`, `MASK_STORE_IDENTITY`, the importer masking branch, and 11 tests were removed; the SID was updated.
- **L-01 held.** The `Data/` sections of `AGENTS.md`, `README.md`, and the SID were not rewritten. `AGENTS.md` was left untouched, so its index and Data/Git-safety bullets still describe the old layout.
- **L-09/D-17 held with L-01**: the `Data/archive/` claim lives in the README Data section.
- Not done, as instructed: S-01, D-09, D-04–D-07, D-14, and everything in Section 9.

Measured result: 195 → 183 tracked files; 181 → 174 tracked text files; 35,783 → 34,683 tracked text lines; 26 settings fields (unchanged); `.env.example` 32 → 26 variables; Python pins 10 → 11 (`httpx` moved to runtime, `pydantic` pinned); tests 448 → 437 (the 11 removed tests covered the deleted anonymizer and importer masking).

---

## Appendix A — Per-file line counts (tracked text files)

### ai

| Lines | File |
|---:|---|
| 5 | `ai/__init__.py` |
| 1,128 | `ai/agent.py` |
| 92 | `ai/config.py` |
| 117 | `ai/contract.py` |
| 1 | `ai/evals/__init__.py` |
| 531 | `ai/evals/cases.yaml` |
| 878 | `ai/evals/run.py` |
| 1,027 | `ai/funnel.py` |
| 74 | `ai/language.py` |
| 538 | `ai/model_check.py` |
| 590 | `ai/output_guard.py` |
| 119 | `ai/pre_router.py` |
| 325 | `ai/prompts.py` |
| 377 | `ai/render.py` |
| 96 | `ai/rules.yaml` |
| 331 | `ai/service.py` |
| 1 | `ai/tests/__init__.py` |
| 370 | `ai/tests/test_agent.py` |
| 394 | `ai/tests/test_agent_gemini.py` |
| 173 | `ai/tests/test_evals.py` |
| 242 | `ai/tests/test_fallback.py` |
| 450 | `ai/tests/test_funnel.py` |
| 18 | `ai/tests/test_language.py` |
| 230 | `ai/tests/test_model_check.py` |
| 321 | `ai/tests/test_output_guard.py` |
| 49 | `ai/tests/test_pre_router.py` |
| 68 | `ai/tests/test_prompts.py` |
| 192 | `ai/tests/test_render.py` |
| 452 | `ai/tests/test_service.py` |
| 47 | `ai/tests/test_text.py` |
| 746 | `ai/tests/test_tools.py` |
| 86 | `ai/text.py` |
| 59 | `ai/tools/__init__.py` |
| 79 | `ai/tools/base.py` |
| 128 | `ai/tools/compare_variants.py` |
| 135 | `ai/tools/find_products.py` |
| 75 | `ai/tools/get_details.py` |
| 148 | `ai/tools/get_variants.py` |
| 72 | `ai/tools/human_handoff.py` |
| 101 | `ai/tools/list_brands.py` |
| 124 | `ai/tools/list_products.py` |
| 186 | `ai/tools/payloads.py` |
| 77 | `ai/tools/registry.py` |
| 172 | `ai/tools/validation.py` |

### backend

| Lines | File |
|---:|---|
| 1 | `backend/__init__.py` |
| 1 | `backend/api/__init__.py` |
| 180 | `backend/api/auth.py` |
| 338 | `backend/api/conversations.py` |
| 72 | `backend/api/dev.py` |
| 10 | `backend/api/health.py` |
| 1 | `backend/channels/__init__.py` |
| 79 | `backend/conversations/__init__.py` |
| 52 | `backend/conversations/auto_resolve.py` |
| 32 | `backend/conversations/dedupe.py` |
| 68 | `backend/conversations/delivery.py` |
| 44 | `backend/conversations/handoff.py` |
| 169 | `backend/conversations/jobs.py` |
| 127 | `backend/conversations/runtime.py` |
| 175 | `backend/conversations/state_machine.py` |
| 365 | `backend/conversations/worker.py` |
| 1 | `backend/core/__init__.py` |
| 69 | `backend/core/config.py` |
| 45 | `backend/core/security.py` |
| 1 | `backend/ingestion/__init__.py` |
| 325 | `backend/ingestion/anonymizer.py` |
| 334 | `backend/ingestion/knowledge_importer.py` |
| 95 | `backend/ingestion/prices.py` |
| 1,152 | `backend/ingestion/product_importer.py` |
| 59 | `backend/ingestion/product_mapping.yaml` |
| 84 | `backend/ingestion/readers.py` |
| 36 | `backend/ingestion/urls.py` |
| 169 | `backend/ingestion/values.py` |
| 129 | `backend/main.py` |
| 1 | `backend/schemas/__init__.py` |
| 149 | `backend/schemas/conversations.py` |
| 1 | `backend/scripts/__init__.py` |
| 177 | `backend/scripts/anonymize_knowledge.py` |
| 89 | `backend/scripts/check_llm.py` |
| 95 | `backend/scripts/import_knowledge.py` |
| 104 | `backend/scripts/import_products.py` |
| 112 | `backend/scripts/prepare_knowledge_source.py` |
| 200 | `backend/scripts/scan_secrets.py` |
| 97 | `backend/scripts/seed_data.py` |
| 83 | `backend/scripts/seed_owner.py` |
| 87 | `backend/startup_llm.py` |
| 1 | `backend/tests/__init__.py` |
| 124 | `backend/tests/test_anonymizer.py` |
| 128 | `backend/tests/test_dev_api.py` |
| 12 | `backend/tests/test_health.py` |
| 75 | `backend/tests/test_import_boundaries.py` |
| 204 | `backend/tests/test_jobs.py` |
| 132 | `backend/tests/test_knowledge_importer.py` |
| 50 | `backend/tests/test_prices.py` |
| 92 | `backend/tests/test_privacy.py` |
| 410 | `backend/tests/test_product_importer.py` |
| 73 | `backend/tests/test_seed_owner.py` |
| 145 | `backend/tests/test_startup_llm.py` |
| 102 | `backend/tests/test_state_machine.py` |
| 22 | `backend/tests/test_urls.py` |
| 65 | `backend/tests/test_values.py` |
| 474 | `backend/tests/test_worker.py` |

### database

| Lines | File |
|---:|---|
| 4 | `database/__init__.py` |
| 41 | `database/alembic.ini` |
| 63 | `database/migrations/env.py` |
| 180 | `database/migrations/versions/2f5aea35c96a_phase_2_schema.py` |
| 30 | `database/migrations/versions/3a1b2c4d5e6f_variant_flavor_and_url.py` |
| 143 | `database/migrations/versions/956be5354552_phase_1_schema.py` |
| 204 | `database/migrations/versions/b7c9d1e2f3a4_catalog_funnel_schema.py` |
| 31 | `database/models/__init__.py` |
| 100 | `database/models/ai.py` |
| 24 | `database/models/base.py` |
| 91 | `database/models/conversation.py` |
| 31 | `database/models/customer.py` |
| 80 | `database/models/handoff.py` |
| 60 | `database/models/knowledge.py` |
| 67 | `database/models/message.py` |
| 106 | `database/models/product.py` |
| 30 | `database/models/user.py` |
| 53 | `database/search/__init__.py` |
| 151 | `database/search/brand_aliases.yaml` |
| 252 | `database/search/catalog_config.py` |
| 79 | `database/search/categories.yaml` |
| 78 | `database/search/normalize.py` |
| 720 | `database/search/products.py` |
| 29 | `database/search/subtype_rules.yaml` |
| 106 | `database/search/synonyms.py` |
| 161 | `database/search/synonyms.yaml` |
| 97 | `database/session.py` |
| 1 | `database/tests/__init__.py` |
| 40 | `database/tests/test_migrations.py` |
| 141 | `database/tests/test_models.py` |
| 39 | `database/tests/test_normalize.py` |
| 328 | `database/tests/test_search.py` |
| 88 | `database/tests/test_session.py` |
| 17 | `database/tests/test_smoke.py` |
| 59 | `database/tests/test_synonyms.py` |

### frontend

| Lines | File |
|---:|---|
| 9 | `frontend/AGENTS.md` |
| 36 | `frontend/README.md` |
| 29 | `frontend/next.config.ts` |
| 6,902 | `frontend/package-lock.json` |
| 27 | `frontend/package.json` |
| 11 | `frontend/src/app/(dashboard)/analytics/page.tsx` |
| 11 | `frontend/src/app/(dashboard)/inbox/page.tsx` |
| 20 | `frontend/src/app/(dashboard)/layout.tsx` |
| 11 | `frontend/src/app/(dashboard)/products/page.tsx` |
| 11 | `frontend/src/app/demo-store/page.tsx` |
| 84 | `frontend/src/app/globals.css` |
| 31 | `frontend/src/app/layout.tsx` |
| 11 | `frontend/src/app/login/page.tsx` |
| 12 | `frontend/src/app/playground/page.tsx` |
| 12 | `frontend/src/app/widget/page.tsx` |
| 45 | `frontend/src/components/AuthGuard.tsx` |
| 151 | `frontend/src/components/DashboardShell.tsx` |
| 121 | `frontend/src/components/DemoStoreView.tsx` |
| 92 | `frontend/src/components/LoginForm.tsx` |
| 26 | `frontend/src/components/MessageText.tsx` |
| 402 | `frontend/src/components/Playground.tsx` |
| 190 | `frontend/src/components/WidgetChat.tsx` |
| 218 | `frontend/src/components/analytics/AnalyticsView.tsx` |
| 36 | `frontend/src/components/badges.tsx` |
| 143 | `frontend/src/components/icons.tsx` |
| 91 | `frontend/src/components/inbox/ContextPane.tsx` |
| 170 | `frontend/src/components/inbox/ConversationList.tsx` |
| 264 | `frontend/src/components/inbox/ConversationPane.tsx` |
| 357 | `frontend/src/components/inbox/InboxView.tsx` |
| 361 | `frontend/src/components/products/ProductsView.tsx` |
| 218 | `frontend/src/lib/api.ts` |
| 19 | `frontend/src/lib/attention-context.tsx` |
| 168 | `frontend/src/lib/demo-context.tsx` |
| 922 | `frontend/src/lib/demo-data.ts` |
| 371 | `frontend/src/lib/preview-import.ts` |
| 119 | `frontend/src/lib/types.ts` |
| 34 | `frontend/tsconfig.json` |

### Docs and root

| Lines | File |
|---:|---|
| 954 | `Docs/AI_Sales_Customer_Operations_Agent_SID.md` |
| 203 | `Docs/dashboard-prototype.html` |
| 63 | `AGENTS.md` |
| 118 | `README.md` |
| 32 | `conftest.py` |
| 3 | `pytest.ini` |
| 2 | `requirements-dev.txt` |
| 8 | `requirements.txt` |
