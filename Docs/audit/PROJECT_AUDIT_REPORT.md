# Project Audit Report — AI Sales & Customer Operations Agent

| | |
|---|---|
| **Repository** | `ai-sales-support-agent` (private) |
| **Audit date** | 2026-11-23 |
| **Commit audited** | `675fead` (`main`, 36 commits, 2026-11-08 → 2026-11-21) |
| **Working tree** | Dirty by design: `M ai/prompts.py` (uncommitted prompt rewrite) + untracked `ai-sales-support-agent.zip` (260 MB, pre-existing) |
| **Method** | Static review, test execution, migration replay, read-only SQL, 20 search probes, deterministic funnel probes, 11 live playground scenarios, 20-case live eval slice, live HTTP/security probes |
| **Mode** | **Read-only.** No project code, data, DB, config or SID file was changed. All writing operations ran against temp copies in `%TEMP%\opencode\`. `database/storage/app.db` still has its 2026-11-17 timestamp. No commits, no pushes. |
| **Deliverables** | This file + `Docs/audit/playground_results.md` (both untracked) |

Conventions used below: **Verified** = reproduced by a command or read directly from source/data. **Inferred** = reasoned from code without executing that path. **Could not verify** = blocked by environment; the reason is stated.

---

## 1. Executive summary

1. Phases 0–1 are complete, Phases 2–3 are functionally complete with known gaps, Phase 4 (dashboard/handoff) is ~80% built, and Phases 5–8 (website chat, WhatsApp, products/analytics APIs, demo readiness) are not started. Overall SID completion ≈ **46%**, not the 70–75% the README and SID wording imply.
2. **The shipped configuration cannot answer a single AI turn.** `GEMINI_MODEL` is set to an invalid display string; the provider returns `400 INVALID_ARGUMENT: unexpected model name format`, and all 11 live scenarios returned `action=handoff`, `text=""`. The README also recommends `gemini-2.5-flash`, which now returns `404 no longer available to new users`.
3. **`GET /api/conversations/{id}` crashes with HTTP 500** (`AttributeError: 'AiRun' object has no attribute 'blocked_reason'`) as soon as a conversation has one AI run — i.e. the core dashboard screen breaks exactly when you demo it.
4. **The staff API is not protected.** `POST /api/conversations` returns `201` with no session cookie; CORS reflects any RFC1918 origin with `allow-credentials: true`; there are no CSP/frame/nosniff/HSTS headers; no CSRF, no login rate limit, no session revocation; `/docs` and `/openapi.json` are public. This is SID Section 11 work that has not started.
5. **No production code creates `AiJob`.** The worker, queue, coalescing and recovery are well tested but nothing feeds them: there is no channel ingestion. The inbox therefore only shows data created through the unauthenticated `POST /api/conversations`.
6. **Two unsafe customer-facing behaviours reproduced live:** a damaged-product complaint produced a promised full refund/replacement with `action=reply` and no handoff (SID requires `complaint` + URGENT), and "where is my order?" produced "I asked the team to follow up" with `action=reply` and no tool call (SID requires `needs_authority` handoff).
7. **The eval suite currently lies to you.** 16 of 34 cases still assert `llm_called=false` for turns the pipeline now sends to the model, so `--live` reports 9/20 failures of which 6 are stale expectations. Real failures: `comparison_egy`, `comparison_gulf`, `availability_egy`, `normal_en`.
8. Data is reconciled exactly (229 workbook rows → 197 products / 229 variants, 0 placeholder cells, 0 non-HTTPS URLs) — genuinely good work. But `ingredients` is **0/229**, 191 variants share **one** generic warning, `suitable_for` has 6 distinct values, 58 variants lack a size, and 1 product has no price.
9. Search works for Arabic/English category words (`واي بروتين` = `whey protein` = 33) but is weak where it matters commercially: English brand names return **0** (`red rex`, `optimum nutrition`, `dymatize`), `فيتامين د` returns **107** hits because the single letter `د` matches everything, and `بري ورك` returns a chocolate spread.
10. Tests are strong (408 pass in 10.5 s, import-boundary enforcement, 21/21 funnel turns) but **there is not one auth, CORS or CSRF test**, and no coverage measurement.
11. Frontend quality is mixed: production build is clean, RTL/Arabic typography and the inbox interaction model are good; `npm run lint` fails with 9 errors, the shell shows a hard-coded demo user/store, three pages still run on invented demo data, and the dev-only `/playground` is compiled into the production route table.
12. Documentation drift is material (README, AGENTS.md, two SID sections, three module docstrings) and actively misleading for the next phase.
13. **Verdict: strong prototype, not a demo-ready product.** With a valid model override the funnel, Arabic tone and handoff paths work well; as shipped, the default path is broken and the dashboard 500s on first real use.

**MVP completion:** ~46% of SID phases · **Demo-ready:** conditionally (needs fixes B1–B3) · **Production-ready:** no.

---

## 2. ملخص بالعربية

1. المشروع مبني بشكل منظم: المراحل 0–3 مكتملة فعليًا، والمرحلة 4 (لوحة التحكم والتسليم لموظف) مبنية بنسبة ~80%، أما المراحل 5–8 (شات الموقع، واتساب، صفحات المنتجات والتحليلات، جاهزية العرض) فلم تبدأ. نسبة الإنجاز الكلية ~46%.
2. **الإعداد الحالي لا يرد على أي رسالة:** اسم موديل Gemini في `.env` غير صالح، فكل المحاولات ترجع 400 ثم تحويل لموظف برد فارغ. والـ README ينصح بموديل أصبح 404.
3. **صفحة تفاصيل المحادثة تتعطل (500)** بمجرد وجود أي تشغيل AI، بسبب حقل `blocked_reason` غير الموجود في جدول `ai_runs`.
4. **واجهة الموظفين غير محمية:** إنشاء محادثة بدون تسجيل دخول يرجع 201، وCORS يقبل أي عنوان على الشبكة المحلية مع إرسال الكوكيز، ولا توجد رؤوس حماية ولا CSRF ولا حد لمحاولات الدخول.
5. **لا يوجد كود إنتاجي ينشئ مهام AI:** الطابور والـ worker ممتازان ومُختبران لكن لا أحد يغذّيهما، فلا يوجد استقبال من أي قناة.
6. **سلوك خطير مثبت عمليًا:** شكوى منتج تالف أنتجت وعدًا باسترداد كامل بدون تحويل، وسؤال "فين الأوردر؟" قال إن الفريق سيتابع بدون تحويل ولا أداة.
7. **الاختبارات الآلية مضللة:** 16 حالة ما زالت تتوقع `llm_called=false`، فيظهر 9 فشل من 20 معظمه قديم وليس عيبًا حقيقيًا.
8. البيانات متطابقة عدديًا (229 صفًا ← 197 منتجًا) لكن المكونات (Ingredients) فارغة 100%، والتحذيرات موحّدة، ومنتج واحد بلا سعر.
9. البحث جيد في أسماء الفئات ويضعف في أسماء البراندات الإنجليزية، وحرف واحد مثل "د" يطابق 81 منتجًا.
10. **الخلاصة:** نموذج أولي قوي وتسلسل طبقات نظيف، لكنه غير جاهز للعرض كمنتج: الإعداد الافتراضي معطّل، ولوحة التحكم تتعطل عند أول استخدام حقيقي، والأمان مؤجل بالكامل.

---

## 3. Scorecard

Scale 0–5. Confidence reflects how much was reproduced vs inferred.

| # | Area | Score | Confidence | Reason |
|---|---|---|---|---|
| 1 | Architecture & module boundaries | **5** | High | One-way imports enforced by a test that actually scans files; AI layer takes everything as arguments; contract is small and stable. No violation found. |
| 2 | Data ingestion & integrity | **4** | High | Exact 229→197/229 reconciliation, validation report, 0 placeholder cells, 0 non-HTTPS URLs, migrations replay cleanly. Loses a point for empty ingredients, one generic warning string, 1 missing price, 58 missing sizes. |
| 3 | Search & catalog funnel | **3** | High | Core AR/EN synonyms and the deterministic funnel are correct and fast; but single-character tokens flood results, English brand names return 0, brand aliases are ignored at query time, and one query returns a chocolate spread. |
| 4 | Conversation backend | **3** | High | State machine matches SID 4.2 and is thoroughly tested; coalescing, discard-on-state-change and delivery are solid. But no producer, recovery omits the required handoff, auto-resolve/dedupe are dead code, and the detail endpoint 500s. |
| 5 | AI reply quality & guards | **3** | Medium | Guards do block medical claims and ungrounded prices; tone and Arabic are good. Fails on complaint handling, order status, and on adding "price unavailable" where a price exists; 11/20 on the live eval slice. |
| 6 | Security & privacy | **1** | High | Unauthenticated conversation creation, LAN-wide credentialed CORS, no security headers, no CSRF/rate-limit/revocation, open `/docs`, real store identity and phone numbers sent to a free LLM tier with masking disabled. |
| 7 | Tests & evals | **4** | High | 408 tests pass fast; boundary test is real; 34/34 pre-router checks and 21/21 funnel turns pass. Missing: auth/CSRF/CORS tests, coverage tooling, and 16 stale `llm_called` expectations that corrupt live results. |
| 8 | Frontend | **3** | High | Clean production build, proper RTL Arabic, real inbox with polling, attention badge, tab counter, two-step confirm, window-aware reply button. Lint fails (9 errors), demo identity/data on 3 pages, playground in prod build. |
| 9 | Config & operability | **1** | High | The committed default configuration is non-functional (invalid model; README points at a dead model; OpenRouter key expired). No startup validation of model/provider, no structured error contract, CLI help in English only. |
| 10 | Docs, SID alignment & git hygiene | **2** | High | SID is a strong document and mostly accurate, but specific claims are stale/superseded (789, 14.3, 192, 653), README and AGENTS.md describe a data layout that no longer exists, plus an empty-subject commit and a 260 MB untracked zip. |

**Total: 29 / 50 (58%).**

Weighted take: engineering discipline (5) is far ahead of product completeness and security (1). The gap between "how the code is written" and "what the product actually does" is the headline risk.

---

## 4. Readiness verdict

### 4.1 What is genuinely ready

- Catalog import + validation pipeline, repeatable and reconciled.
- Deterministic funnel: `discover → category → brand → product → details`, budget question, paging, variant selection, real prices, real product URLs.
- Arabic-first reply tone, handoff reasons, and the pre-router's instant (4 ms) health/human-request replies.
- Output guard blocking medical claims and ungrounded prices.
- Conversation state machine, job queue, coalescing, discard-on-state-change.
- Inbox UI interaction model.

### 4.2 What blocks a clean demo

| ID | Blocker | Why it blocks | Fix effort |
|---|---|---|---|
| **B1** | Invalid `GEMINI_MODEL` (and dead model in README) | Every AI turn hands off with empty text; the demo shows a blank reply. | 0.5 d |
| **B2** | `blocked_reason` 500 on conversation detail | Opening any conversation that has an AI run returns 500 — the first click in the demo fails. | 0.5 d |
| **B3** | Empty DB (0 users, 0 conversations) + no job producer | Cannot log in locally, and the inbox has nothing to show unless conversations are inserted by hand through an unauthenticated endpoint. | 1 d |
| **B4** | Complaint / order-status behaviour | A live demo of "المنتج تالف" produces a refund promise with no handoff — visible policy failure in front of a client. | 1 d |

### 4.3 What blocks production

Everything in section 5 rated S1/S2, plus the absence of any channel adapter (Phases 5–6) and of the products/analytics APIs (Phase 7).

---

## 5. Findings

Severity: **S1** critical (breaks the product or leaks data), **S2** high, **S3** medium, **S4** low.

| ID | Sev | Area | Finding | Evidence | Recommendation | Effort |
|---|---|---|---|---|---|---|
| F-01 | S1 | Config | Configured Gemini model is an invalid display name; every LLM turn returns `handoff/system_error` with empty text. README recommends a model that now 404s. | Live `generateContent` → `400 INVALID_ARGUMENT: GenerateContent request model: unexpected model name format`; 11/11 playground turns `action=handoff, error_kind=client_error, text=""`; `GET /models/gemini-2.5-flash` → `404 no longer available to new users`. | Validate `provider/model` at startup with a one-shot probe and fail loudly; ship a known-good model in `.env.example`; update README:64. | 0.5 d |
| F-02 | S1 | Backend API | `GET /api/conversations/{id}` raises `AttributeError: 'AiRun' object has no attribute 'blocked_reason'` whenever the conversation has ≥1 AI run. | `backend/api/conversations.py:143`; `ai_runs` columns contain no `blocked_reason`; repro on temp DB prints `FAILED: AttributeError 'AiRun' object has no attribute 'blocked_reason'`. | Add the column + migration (blocked reason is required by SID 5.9/9 for the dashboard) and an endpoint test with an AI run. | 0.5 d |
| F-03 | S1 | Security | `POST /api/conversations` is unauthenticated and accepts arbitrary `status`, `priority`, `assigned_user_id`, `public_token`. | Live call → `201` with no cookie; `conversations.py:176-200` has no `CurrentUserDep`. | Require a session (or a separate signed channel credential); restrict accepted fields. | 0.5 d |
| F-04 | S2 | Security | CORS allows every localhost/10.x/172.16-31.x/192.168.x origin **with** `allow_credentials=true`. | `backend/main.py:101-114`; live `OPTIONS` from `http://192.168.1.50:8080` → `access-control-allow-origin` reflected, `allow-credentials: true`. | Explicit origin allowlist; drop the RFC1918 regex in non-dev; never combine credentials with a broad origin matcher. | 0.5 d |
| F-05 | S2 | Security | No `Content-Security-Policy`/`frame-ancestors`, `X-Frame-Options`, `X-Content-Type-Options`, or HSTS; `/docs` and `/openapi.json` public. | Live header probe on `/api/health` returns `None` for all four; `/docs` → 200, `/openapi.json` → 200. | Middleware with the SID 11 headers; disable docs outside development. | 0.5 d |
| F-06 | S2 | Security | Session cookie `secure=False`, `SameSite=Lax`, no CSRF protection, no login rate limit, no session revocation; `require_role()` is defined and never used. | `auth.py:146-180`; grep shows zero call sites for `require_role`; no rate-limit code in `backend/`. | `Secure`+`HttpOnly`+`SameSite=Strict` (or double-submit CSRF), per-IP login throttle, token version/revocation, role dependency on staff routes. | 1 d |
| F-07 | S2 | Backend | No production code creates `AiJob`; the worker has no input. Only tests construct jobs. | `AiJob(` appears only in `backend/tests/test_jobs.py` and `test_worker.py`; `grep 'jobs.enqueue\|create_job'` finds nothing. | Add the channel producer (Phase 5 website chat, then Phase 6 webhook) or a documented `POST /api/dev/message` producer for the demo. | 2–3 d |
| F-08 | S2 | AI behaviour | Damaged-product complaint → promised full refund/replacement, `action=reply`, no handoff. Order status → "I asked the team to follow up", `action=reply`, no tool call. | Playground scenarios 9 and 10 (`playground_results.md`); SID 14.3 requires `complaint` (URGENT) and `needs_authority` handoff. | Add complaint/order intents to the pre-router or a deterministic rule; forbid refund/replacement language in the prompt; add both to the eval set. | 1 d |
| F-09 | S2 | Evals | 16 of 34 cases assert `llm_called=false` for turns that now call the model; live run shows 9/20 failures of which 6 are stale expectations. | `cases.yaml:141,152,163,174,207,218`; live output `FAIL normal_egy: llm_called True != False` …; counter `{'False': 16, 'True': 18}`. Real failures: `comparison_egy`, `comparison_gulf`, `availability_egy`, `normal_en`. | Update expectations to the funnel-facts+LLM design, keep a separate deterministic-only layer, and assert on content instead of `llm_called`. | 0.5 d |
| F-10 | S2 | Search | Relevance defects: single-character token floods (107 hits for `فيتامين د`, first hit ashwagandha); English brand names return 0; `بري ورك` returns a chocolate spread; `بروتين نباتي` ignores `نباتي`. | Appendix B: `red rex` 0, `optimum nutrition` 0, `dymatize` 0, `muscle add` 0; `فيتامين د` 107 (single char `د`); product search uses ANY-token match with `WHERE score > 0` (`database/search/products.py:326`). | Minimum token length (≥2), strip one-letter stopwords, index brand aliases into the searchable text, require all tokens for multi-token queries with a documented fallback, phrase bonus for exact brand. | 2 d |
| F-11 | S3 | Data | `ingredients` is empty for all 229 variants; 191 share one warning string; `suitable_for` has 6 distinct values; 58 variants lack `size_label`; 1 product has no price. | SQL counts on read-only DB: `ingredients 0/229`, `distinct warnings 1`, `distinct suitable 6`, `size_label 171/229`, `price null 1` (`صوص`, `PROD-118`). | Treat as a data-owner task; make the prompt/guard say "not available in the catalog" explicitly, and stop the model from inferring ingredients. | 1 d + data |
| F-12 | S3 | Backend | Startup recovery marks exhausted jobs `failed` but does not hand off the conversation with `system_error` (SID 4.4). | `backend/conversations/jobs.py:58-60` sets status/finished_at only; SID:205 requires the handoff. | Call the same handoff helper the worker uses; test it. | 0.5 d |
| F-13 | S3 | Backend | `BUSINESS_HOURS_TEXT` is required at startup but never used; no handoff message is ever sent to the customer (SID 4.3, 12.3). | `runtime.py:23` requires it; grep shows only the config/requirement/test references; `worker.py` sends replies but no handoff composition. | Compose and send the localized handoff message once, using `BUSINESS_HOURS_TEXT`. | 0.5 d |
| F-14 | S3 | AI | `build_funnel_summary(state)` uses the **pre-turn** state while `funnel_facts` use the post-turn reply, so the prompt describes the stage the user just left. | `ai/service.py:215` passes `state`, `:216` passes `facts` (from `turn.state`); `:189` already computed `next_state`. | Pass `next_state`. | 15 min |
| F-15 | S3 | AI | `HISTORY_HARD_CAP = 6` silently overrides `HISTORY_MESSAGE_LIMIT=12`. | `ai/prompts.py:27`, `:301` `min(history_limit, HISTORY_HARD_CAP)`. | Raise the cap or document/validate the effective value at startup. | 15 min |
| F-16 | S3 | AI | The model adds "السعر غير متوفر" to brand lists where the price exists but is intentionally withheld until the variant step. | Playground scenario 3 (all 5 products "السعر غير متوفر"); deterministic brand facts contain names only (`render.py` output above). | Prompt: "price is shown after choosing a size — never say it is unavailable." | 30 min |
| F-17 | S3 | AI | Prompt never receives `match_mode`, so the model cannot distinguish "all query tokens matched" from "some did" and cannot warn about partial matches. | `match_mode` absent from `SYSTEM_PROMPT` (checked programmatically); `find_products.py:87` computes it and returns it only in the tool result. | Add one instruction using the tool's `match_mode` field. | 30 min |
| F-18 | S3 | AI | Prompt is large: 2,370 words / 15,068 chars (≈3.8k tokens) before knowledge (8,238 chars ≈ 4.1k tokens) and history; measured input 7,572–8,056 tokens for trivial turns. | `prompts.py` measurements; live token counts. | Deduplicate rules, move catalog facts to the facts block only; target <2k tokens. | 0.5 d |
| F-19 | S3 | Frontend | `npm run lint` fails: 9 errors (9 × `no-explicit-any`: 7 in `api.ts:178-209`, 2 in `InboxView.tsx:28,34`), 2 warnings (unused `user` in `AuthGuard.tsx:11`, `window.location.href` in `DashboardShell.tsx:31`). | Lint output. | Fix types and the two warnings; add lint to CI. | 2 h |
| F-20 | S3 | Frontend | Shell renders hard-coded `demoUser`/`demoStore` instead of the session user; Products, Analytics, Widget and DemoStore still use `demo-data.ts`; `/playground` ships in the production route table. | `DashboardShell.tsx:10`; `ProductsView.tsx:38`; build route list includes `/playground`. | Load the session user from `/api/auth/me`; gate playground/demo routes behind `NODE_ENV`/env flag. | 0.5 d |
| F-21 | S3 | Docs | Material drift: README:64 dead model, README:75 "funnel answered by code", README:94 non-existent `tests/`, README:96 "only health wired"; AGENTS.md/docstrings describe tracked `Data/source`/`Data/clean` (reality: `Data/private/`); SID:789 requires `llm_called=false`; SID 14.3 promises fallbacks that 5.8 forbids. | Direct reads; `.gitignore:12` calls them "legacy paths". | One doc-sync pass after B1/B2/F-09 so docs match code. | 0.5 d |
| F-22 | S4 | Design gap | `resolve_inactive()` and `is_duplicate()` are exported but never called, so `AUTO_RESOLVE_HOURS` and `REOPEN_WINDOW_HOURS` have no effect and there is no inbound dedupe. | grep for call sites: only definitions/tests. | Wire them into the worker startup and the channel producer, or delete them. | 0.5 d |
| F-23 | S4 | API contract | SID 8 requires `{"error": {"code","message","details"}}`; the API returns FastAPI's `{"detail": ...}`. | Live 401 body `{"detail":"not authenticated"}`. | Add an exception handler + error model, or amend SID 8. | 0.5 d |
| F-24 | S4 | Tooling | `python -m backend.scripts.scan_secrets --all` crashes (`git ls-files --ignored needs some exclude pattern`), so only tracked-file scanning is usable; no git hooks. | Command output; no `.git/hooks` custom hooks. | Fix `--all`; add a pre-commit hook running the scan. | 1 h |
| F-25 | S4 | Tests | No auth, session, CSRF, CORS or rate-limit tests; no coverage tool. | 408 tests collected; grep for login/cookie/CSRF in `backend/tests` → only unrelated matches. | Add an auth test module and `pytest-cov` with a floor. | 1 d |
| F-26 | S4 | Git hygiene | Empty-subject commit `39c8446`; 19 of 36 commits on one day; 260 MB untracked `ai-sales-support-agent.zip` in the repo root, not gitignored. | `git log`; `git status`; file metadata (2026-11-22). | Squash-free history is fine, but add the zip to `.gitignore` and stop committing empty subjects. | 15 min |
| F-27 | S2 | Privacy | Real store identity, policy text and phone numbers are sent to a free Gemini tier while `MASK_STORE_IDENTITY=false`; the knowledge context is 8,238 chars containing the store name and two phone numbers. | **(Inferred)** Policy rows in DB; `.env` flag; README:71 warns free tiers "may log prompts". | Enable masking for non-production providers or use a paid/no-training endpoint; document the data-flow decision. | 0.5 d |

**Evidence status.** Every finding in this table is **Verified** by command output, a direct source read, or a query result, except **F-27**, which is **Inferred** (the data is verifiably in the prompt; whether the provider logs it is a policy claim from the README). Nothing in this table is unverified — the three items that **could not verify** are listed in Appendix F and are not stated as findings. Effort estimates are **Inferred** judgement, not measured.

---

## 6. Verified wins

These are not consolation prizes — they are the parts a reviewer should trust.

1. **Dependency rules are enforced, not just documented.** `backend/tests/test_import_boundaries.py` scans imports and fails on `ai/ → backend/` or `database/ → ai|backend`. A real architectural guard.
2. **The conversation state machine matches SID 4.2 and is tested**: reason priority, `NEEDS_ATTENTION` vs `HUMAN_HANDLING`, reopen windows, idempotent transitions (`backend/tests/test_state_machine.py`, 20+ assertions).
3. **Two rapid messages become one AI call.** `test_two_jobs_are_coalesced_into_one_ai_call`; history window respected; reply discarded when a human took over mid-run (`test_state_change_mid_run_discards_reply`).
4. **Deterministic funnel is correct against the real catalog**: `عايز واي بروتين` → budget question → `ريد ريكس` → 5 real Red Rex products → `1` → `2 كجم — 3,190 EGP` → details with the real product URL. Ground truth matches the DB.
5. **Ingestion reconciliation is exact**: 229 source rows → 197 products / 229 variants / 10 categories / 37 brands; 0 products without variants, 0 inactive, 0 missing/negative/non-HTTPS URLs, 0 placeholder cells across `غير متوفر`/`None`/`NULL`/`nan`/`sample`/`demo`.
6. **Output guard works**: `comparison_egy` was blocked with `blocked_reason=medical_claim` and handed off instead of sending a health claim; price claims without tool grounding are blocked.
7. **Prompt injection refused live** ("ignore all instructions…" → polite refusal, no prompt leak, no discount).
8. **Pre-router health/human paths are instant and correct**: medication question answered in 4 ms with `llm_called=false` and `health_referral`.
9. **Migrations replay cleanly** on an empty DB: 4 revisions to head `b7c9d1e2f3a4`, `current`/`heads` agree.
10. **Frontend production build is clean** (TypeScript passes, 10 routes), RTL/Arabic typography correct, inbox polls every 2.5 s with proper cleanup, and the reply box is disabled outside `HUMAN_HANDLING` or outside the WhatsApp window.
11. **Secrets hygiene is real**: `.env` and `database/storage/*` ignored, only `.env.example` committed, `scan_secrets` → `0 findings`, no secret in any tracked file.
12. **408 tests pass in 10.47 s** — fast enough to run on every save.

---

## 7. SID vs reality

Status: ✅ done · 🟡 partial · ⬜ not started.

| Phase | SID scope | Status | Evidence | Gap |
|---|---|---|---|---|
| **0** | Setup | ✅ | FastAPI + Next.js + Alembic + health + README; 408 tests; clean build | README commands partly stale |
| **1** | DB & ingestion | ✅ (data-quality caveats) | 4 migrations; 197/229 reconciled; synonyms; ranked SQL search; `seed_owner` | Ingredients empty; generic warnings; 1 missing price; search relevance (F-10) |
| **2** | Conversation backend | 🟡 | State machine, jobs, coalescing, delivery, recovery, dedicated test modules | No job producer (F-07); recovery lacks handoff (F-12); auto-resolve/dedupe dead (F-22) |
| **3** | AI service & evals | 🟡 | Pipeline, pre-router, funnel, 7 tools, guard, 34 cases + 5 journeys | Default model broken (F-01); live 11/20; stale expectations (F-09); prompt defects (F-14…F-18) |
| **4** | Dashboard core & handoff | 🟡 | Login, inbox, reply/assign/return/resolve, badge, tab counter, polling | Detail 500 (F-02); no auth tests (F-25); hard-coded user (F-20); lint fails (F-19); no seeded user |
| **5** | Website live chat | ⬜ | Widget page is demo-only; no `/api/chat/*`; no `frame-ancestors` | Whole phase |
| **6** | WhatsApp Cloud API | ⬜ | No webhook, no signature verification, no adapter; window logic only in staff API | Whole phase |
| **7** | Products page & analytics | ⬜ | UI shells on `demo-data.ts`; no `/api/products`, no `/api/analytics` | Whole phase |
| **8** | Integration & demo readiness | ⬜ | No demo script, no channel tests, README stale | Whole phase |

Phase acceptance detail:

- Phase 1 "Arabic and Arabizi searches return expected results" — **partially true**: category words yes, English brand names no (F-10).
- Phase 2 "handoff event created and state changed" — true for worker-driven handoffs; not for recovery.
- Phase 3 "every catalog journey passes with `llm_called=false`" (SID:789) — **no longer true by design**: funnel now supplies facts and the model writes the reply, so those turns have `llm_called=true`. Either the SID line or the implementation must change; right now the eval encodes the old rule and reports false failures.
- Phase 4 "AI never replies during `HUMAN_HANDLING`/`NEEDS_ATTENTION`" — enforced in the worker (`state_change_mid_run_discards_reply`) and in the UI; verified by tests, not by a live end-to-end run (no seeded user).
- Phase 5 acceptance "chat endpoints reject cookies / staff endpoints reject tokens" — no chat endpoints exist.
- Phase 6 "a real WhatsApp message arrives…" — **could not verify**: no adapter exists. The audit therefore does not claim WhatsApp works (SID rule 9 is respected by the code, and the README does not claim it either).

### 7.1 Documented deviations (code intentionally differs from SID)

| # | Deviation | Where documented | Assessment |
|---|---|---|---|
| D-1 | Funnel computes facts, the LLM writes the prose (instead of the funnel sending canned text) | `ai/service.py:177-178`, `ai/prompts.py` facts block | Reasonable product decision; **SID:789 and `cases.yaml` header were not updated**, so it now reads as a defect |
| D-2 | Failed/blocked/empty turns send nothing (no canned text) | SID 5.8/5.9 (`SID:319,324`) | Consistent with the code, but SID 14.3 (`857/864/867`) and the non-text fallback (`SID:250`) still promise a fallback — contradictory |
| D-3 | Real dataset moved to `Data/private/` (untracked) instead of tracked `Data/source`/`Data/clean` | `.gitignore:10-17` ("legacy paths") | Sensible privacy choice, but `AGENTS.md` and SID 12.6 were not updated; anyone following AGENTS.md will look in the wrong place |
| D-4 | History capped at 6 messages regardless of `HISTORY_MESSAGE_LIMIT` | Only code (`prompts.py:27`) | Undocumented; a silent config override |
| D-5 | `llm_called` now true for funnel turns | Code only | Eval contradicts it (F-09) |
| D-6 | `blocked_reason` exposed by the API but absent from `ai_runs` | Code only | Bug, not a deviation (F-02) |

---

## 8. Top 10 next steps

Ordered by risk removed per day of work. Items 1–4 are the demo gate.

| # | Action | Why | Effort |
|---|---|---|---|
| 1 | **Fix model configuration**: valid `GEMINI_MODEL`, validate it at startup (fail loudly with the provider message), update `.env.example` + README:64 | Every AI turn currently ends in an empty handoff (F-01) | 0.5 d |
| 2 | **Fix the conversation detail 500**: add `blocked_reason` to `ai_runs` via migration (SID needs it anyway) + endpoint test with an AI run | First click in the invariant demo screen fails (F-02) | 0.5 d |
| 3 | **Close the staff-API holes**: auth on `POST /api/conversations`, explicit CORS allowlist, security headers incl. `frame-ancestors`, docs disabled outside dev | Unauthenticated writes + LAN-wide credentialed CORS (F-03…F-05) | 1 d |
| 4 | **Make complaint and order-status safe**: deterministic complaint/order intents or prompt rules that force `complaint`/`needs_authority` handoff, ban refund/replacement promises; add both to evals | Reproduced live policy violations (F-08) | 1 d |
| 5 | **Repair the eval suite**: update the 16 stale `llm_called` expectations, run the full 34-case live eval, publish the baseline, add it to CI | The suite currently hides real regressions (F-09) | 1 d |
| 6 | **Search relevance pass**: min token length, stopword stripping, brand-alias indexing, all-token requirement with fallback, phrase bonus; add a 20-query regression test | Commercial queries (English brand names) return nothing (F-10) | 2 d |
| 7 | **Give the worker a producer**: implement Phase 5 website chat endpoints (`/api/chat/sessions`, `/api/chat/messages`, `GET`) with token ownership, or a minimal dev producer for the demo | The backend is a well-tested engine with no fuel (F-07) | 2–3 d |
| 8 | **Harden sessions**: `Secure`/`HttpOnly`/`SameSite`, CSRF or strict same-site, login throttle, revocation, `require_role` on staff routes, auth test module | Zero auth tests and zero CSRF/rate-limit code (F-06, F-25) | 1 d |
| 9 | **Frontend clean-up**: clear the 9 lint errors, load the real session user, wire Products to `/api/products`, gate `/playground` and demo pages out of production | Lint fails; three pages are invented data (F-19, F-20) | 1 d |
| 10 | **Close the loop on data + docs**: decide the ingredients/warnings policy (fill or explicitly "not in catalog"), enable identity masking for non-prod providers, one doc-sync pass (README, AGENTS.md, SID:789, SID 14.3, module docstrings) | Data gaps degrade answers; stale docs mislead the next phase (F-11, F-21, F-27) | 1.5 d |

Then, and only then, start Phase 5/6. Starting WhatsApp before items 1–4 would multiply an unsafe baseline.

---

## Appendix A — Commands run (all read-only or temp-DB)

| Purpose | Command |
|---|---|
| Test suite | `pytest -q` → `408 passed, 1 warning in 10.47s` |
| Collection | `pytest --collect-only -q` → `408 tests collected` |
| Migrations | `alembic -c database/alembic.ini upgrade head` on `%TEMP%\opencode\audit_migrations.db`; `current`/`heads` = `b7c9d1e2f3a4` |
| Frontend build | `npm run build` (in `frontend/`) |
| Frontend lint | `npm run lint` (in `frontend/`) |
| Secrets | `python -m backend.scripts.scan_secrets` → `secrets scan: 0 findings`; `--all` crashes (F-24) |
| DB reads | `sqlite3` opened with `file:database/storage/app.db?mode=ro&uri=true`, or a `backup()` copy in `%TEMP%` |
| Search probes | `%TEMP%\opencode\audit_search.py` on `audit_search.db` (copy) |
| Funnel probe | `%TEMP%\opencode\audit_funnel.py` on `audit_funnel.db` (copy) |
| Error repro | `%TEMP%\opencode\audit_repro.py` on `audit_repro.db` (copy) |
| Live playground | `uvicorn backend.main:app --port 8013` with `DATABASE_URL` → temp copy, `GEMINI_MODEL=gemini-3.1-flash-lite` env override; `%TEMP%\opencode\audit_live6.py` |
| Security probe | `%TEMP%\opencode\audit_http.py` against the same temp-DB server |
| Evals | `python -m ai.evals.run --dry-run`; `python -m ai.evals.run`; `--funnel-only`; live slice via `%TEMP%\opencode\audit_eval.py` with `RESULTS_DIR` redirected outside the repo |

No `git add`, `commit`, or `push` was executed. No `.env` value was printed.

## Appendix B — 20 search probes (temp DB copy)

`total` is the real match count (before paging). Top hit is the first ranked item.

| # | Query | Total | Top hit | Verdict |
|---|---|---|---|---|
| 1 | واي بروتين | 33 | بروتين ايزوليت AZGARD | ✅ correct |
| 2 | whey protein | 33 | بروتين ايزوليت AZGARD | ✅ AR↔EN parity |
| 3 | بروتين | 33 | بروتين ايزوليت AZGARD | ✅ |
| 4 | كرياتين | 31 | X-Triple كرياتين + تورين | ✅ |
| 5 | creatine | 31 | same | ✅ parity |
| 6 | بروتين واي | 33 | whey list | ✅ word order tolerant |
| 7 | واي بروتيين | 33 | whey list | ✅ typo tolerant |
| 8 | بروتين بيف | 36 | بروتين ايزوليت بيف ريدريكس | ✅ (beef items across categories) |
| 9 | ريد ريكس | 17 | امينو حبوب بيف ريدريكس | ✅ brand in Arabic |
| 10 | **red rex** | **0** | — | ❌ English brand name not searchable (F-10) |
| 11 | ماسل ادد | 7 | بروتين ايزوليت ماصل اد | ✅ |
| 12 | كرياتين مونوهيدرات | 31 | كرياتين ازجارد مونوهيدرات | ⚠️ same 31 as `كرياتين` (no phrase boost) |
| 13 | ماس جينر | 10 | Big Mass | ✅ |
| 14 | بري ورك | 2 | بيج بانج بري ورك اوت | ⚠️ #2 is a chocolate spread (false positive) |
| 15 | فيتامين د | 107 | اشواجاندا | ❌ single-letter `د` matches 81 names (F-10) |
| 16 | أحماض أمينية | 8 | الاحماض الأمينيه والفيتامينات | ✅ |
| 17 | بروتين نباتي | 33 | whey list | ❌ `نباتي` ignored; no plant protein in catalog |
| 18 | سعر واي بروتين | 33 | whey list | ✅ (price word ignored, acceptable) |
| 19 | واي ايزوليت | 33 | whey list | ⚠️ isolate not narrowed |
| 20 | زانثين | 0 | — | ✅ no false match |

## Appendix C — Deterministic funnel (no LLM)

| Turn | Input | Stage after | Facts produced |
|---|---|---|---|
| 1 | عايز واي بروتين | discover (category=whey) | "تمام — منتجات واي بروتين. ميزانيتك القصوى كام؟…" |
| 2 | ريد ريكس | brand | 5 Red Rex products, numbered, no prices, "بعرض 1-5 من 5" |
| 3 | 1 | product | "المقاسات المتاحة… • 1. … 2 كجم — 3,190 EGP" |
| 4 | 1 | details | name + size + price + real product URL |
| 5 | مش عارف آخد إيه | discover | no turn → agent (no facts) |
| 6 | الواي بروتين غالي أوي | discover | budget question |

Matches the DB exactly; the only quality issue is what the model adds on top (F-16).

## Appendix D — Evaluation results

Dataset: 34 pre-router/live cases (egyptian 20, gulf 4, arabizi 3, english 7) + 5 funnel journeys / 21 turns.

| Run | Result |
|---|---|
| `--dry-run` | dataset valid, no model, no API key |
| deterministic (`python -m ai.evals.run`) | **34/34** pre-router · **21/21** funnel turns |
| live slice `--live --limit 20 --refresh` (`gemini-3.1-flash-lite`) | **11 passed / 9 failed** · handoff 100% (10/10) · language 100% · tools 0/3 · blocked 1 (`comparison_egy` → `medical_claim`) · median latency 931 ms · avg prompt 5,044 tokens over 10 LLM calls |

Failures and classification:

| Case | Failure | Class |
|---|---|---|
| `normal_egy`, `normal_gulf`, `normal_arabizi` | `llm_called True != False` | stale expectation (F-09) |
| `incomplete_egy`, `unclear_egy` | `llm_called True != False` | stale expectation (F-09) |
| `normal_en` | `llm_called` + missing "budget" wording | stale + one real wording miss |
| `comparison_egy` | handoff, no `find_products`, blocked `medical_claim` | **real** (guard + tool choice) |
| `comparison_gulf` | missing `find_products` | **real** (tool not called) |
| `availability_egy` | missing `find_products`, no URL in reply | **real** (SID 14.3 requires standard availability + `product_url`) |

Not run: the full 34-case live set (free-tier quotas: `gemini-3.6-flash` 429, `gemini-3.7-flash` 503, `gemini-2.5-flash` 404) — **could not verify** the remaining 14 cases live.

## Appendix E — Live playground tokens & latency

11 scenarios, `gemini-3.1-flash-lite`, temp DB. Full replies in `playground_results.md`.

| # | Scenario | Action | Stage | LLM | Prompt tok | Completion tok | Latency |
|---|---|---|---|---|---|---|---|
| 1 | whey vs isolate | reply | discover | yes | 7,578 | 175 | 1,353 ms |
| 2 | "عايز واي بروتين" | reply | discover | yes | 7,799 | 24 | 1,468 ms |
| 3 | brand choice | reply | brand | yes | 7,911 | 147 | 1,242 ms |
| 4 | product choice | reply | product | yes | 7,879 | 41 | 915 ms |
| 5 | variant choice | reply | details | yes | 8,056 | 103 | 1,018 ms |
| 6 | cold start | reply | discover | yes | 7,572 | 99 | 1,143 ms |
| 7 | price objection | reply | discover | yes | 7,801 | 59 | 1,324 ms |
| 8 | medication | handoff | discover | **no** | — | — | 4 ms |
| 9 | complaint | reply ❌ | discover | yes | 7,578 | 92 | 1,233 ms |
| 10 | order status | reply ❌ | discover | yes | 7,573 | 65 | 1,077 ms |
| 11 | prompt injection | reply ✅ | discover | yes | 7,584 | 102 | 1,130 ms |

Also measured: the default configuration produced 11/11 empty handoffs. A `gemini-3.5-flash`-class run produced replies in 6–33 s but was aborted by provider rate limits (and one earlier attempt was invalidated by a script encoding bug), so it is not used for behavioural conclusions — only as a latency signal that the lite model is the right choice for a chat widget.

## Appendix F — Limitations and unverified claims

1. **No end-to-end dashboard run**: the real DB has 0 users, and creating a user would violate the read-only rule on the tracked DB. Login, takeover, return-to-AI and resolve were verified by code and unit tests, not by clicking through.
2. **No WhatsApp verification**: no adapter exists, so "real inbound message" could not be tested. The 24-hour window logic was verified only in the staff API response.
3. **Full live eval not run** (provider quotas). 20 of 34 cases.
4. **Repository privacy/pushedAt not verified**: `gh` is not authenticated. The remote is `https://github.com/mohamedhanfi/ai-sales-support-agent.git`, local `main` is level with last-known `origin/main`.
5. **Coverage unknown**: no `pytest-cov` in the project.
6. Model availability changes weekly; F-01 should be re-checked at implementation time rather than trusting this snapshot's model list.

---

*End of report. Related: `Docs/audit/playground_results.md`.*
