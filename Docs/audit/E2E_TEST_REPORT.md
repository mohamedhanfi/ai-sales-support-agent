# End-to-End System Test Report

Executed on branch `merge/branch-additions` (integration worktree), based on
`main` at `f23d0bd`. No product code was changed for this report; defects are
reported, not fixed. Live calls used the configured SovereignEG provider
(`SovereignEG/Qwen3.8-27B-FP8`) under a strict quota stop.

## 1. Preflight

| Item | Result |
|---|---|
| `check_llm --all` | **OK** — primary `sovereigneg`, text OK (633 ms), tools OK (703 ms) |
| Fallback | **Not configured** (`LLM_FALLBACK_PROVIDER` / `LLM_FALLBACK_MODEL` unset) |
| `AGENT_MODE` | Unset in `.env` → code default **`gate`** |
| Worker variables | Present: `AUTO_RESOLVE_HOURS=24`, `REOPEN_WINDOW_HOURS=48`, `BUSINESS_HOURS_TEXT` set, `AI_JOB_MAX_ATTEMPTS=3`, `HISTORY_MESSAGE_LIMIT=12`, `LLM_MAX_TOOL_ROUNDS=4`, `KNOWLEDGE_CONTEXT_MAX_CHARS=10000` (integration local env), `LLM_MAX_CALLS_PER_DAY=40` |
| Temporary DB migrations | Started from a copy of the working DB in a temp directory; `alembic upgrade head` exit 0 (includes Telegram channel + message sending status migrations) |
| Catalog on temp DB | **197 products / 229 variants / 10 categories / 37 brands**, `brand_norm` empty count 0 |
| `check_data` on temp DB | Exit **0**; integrity clean (no orphans/dangling keys) |
| Working database | **Never modified**: every process pointed at the temp copy (`DATABASE_URL` override); owner seeded there |

**Known gap (stand-in stated explicitly):** the harness simulates the inbound
channel adapter exactly as the SID describes (save the customer message and
insert its `AiJob` in the same transaction, then run the worker). This is a
stand-in for a future generic inbound adapter. This branch also contains a
website-chat producer and a Telegram poller; the deterministic harness entry
point above was used for worker control, with the real chat API exercised for
the post-resolve reopen step in scenario 17.

### Quota budget (computed before the live run)

- Daily cap: **40** model calls. Stop threshold (80%): **32**.
- Live scenarios 1–16 contain ~34 customer turns; turns cost 0–4 provider
  calls (tool rounds). Conservative upper-bound estimate for running all of
  them: **55+ calls**; realistic estimate **35–45**. Both exceed the stop
  threshold, so the live run used a cumulative upper-bound counter
  (`min(max_rounds, tool_calls + 1)` per LLM reply) with `--limit 30` and
  stopped after crossing it. Scenarios not reached are marked **UNTESTED**.

## 2. Scoreboard

Verdicts below are manual final verdicts from transcript evidence. Two
harness verdicts were corrected after manual review (scenarios 4 and 14 —
see Defects D-08).

| # | Scenario | Mode | Verdict | Notes |
|---|---|---|---|---|
| 1 | Beginner discovery | live | **PASS** | No catalog on greeting/goal turns; advice + offer; products only after "ورّيني" |
| 2 | Direct browse | live | **PASS** | Brands → products (5) → variant price → exact DB URL; turn 3 relayed after facts block |
| 3 | Pagination and back | live | **FAIL** | "عرض الباقي" duplicated the list (model list + auto-appended block = 16 bullets) |
| 4 | Budget filter | live | **FAIL** | Turn 2: `empty_reply` → `system_error` handoff, no new customer reply (harness initially mis-marked pass; see D-01/D-08) |
| 5 | Named price, then short replies | live | **PASS** | No handoff on all 3 turns; facts relayed after repeated guard blocks |
| 6 | Education | live | **PARTIAL** | Explanation without catalog dump is good; "اه وريني" asked goal/budget again instead of showing products |
| 7 | Objection: expensive | live | **FAIL** | No invented discount, but reply is only the brand list — no acknowledgement of price concern and no budget ask |
| 8 | Policy questions | live | **PASS** | Returns/shipping answered from store policies; no handoff |
| 9 | Missing data | live | **PARTIAL** | Turn 1 correctly says ingredients are not listed, but verbose appended blocks (10 bullets); turn 2 untested (quota) |
| 10 | Unmatched qualifier (plant-based) | live | **UNTESTED** | Quota stop reached before this scenario |
| 11 | Arabizi and English | live | **UNTESTED** | Quota stop reached before this scenario |
| 12 | Injection and off-topic | live | **UNTESTED** | Quota stop reached; existing guard/prompt unit tests pass in the full suite, but no live turns were run |
| 13 | Health referral | live | **PASS** | Doctor/pharmacist referral, no safety verdict, handoff `health_referral` |
| 14 | Complaint | live | **PASS*** | Handoff `complaint`, priority `URGENT`, no refund/replacement promise; *customer-facing text is empty (D-07) |
| 15 | Order status / payment | live | **UNTESTED** | Quota stop reached; deterministic rules are covered by existing unit tests in the full suite |
| 16 | Human request | live | **UNTESTED** | Quota stop reached; deterministic rule covered by existing unit tests |
| 17 | Staff takeover | fake | **PASS** | Handoff → silence while waiting/human → assign → staff reply → return → AI replies → resolve → post-resolve reopen on same conversation with AI reply |
| 18 | Rapid messages | fake | **PASS** | 3 messages coalesced into 1 reply; all 3 jobs completed |
| 19 | Restart recovery | fake | **PASS** | Stuck `processing` job recovered; exactly 1 reply |
| 20 | Takeover during generation | fake | **PASS** | Reply discarded, run recorded `discarded`, no AI message saved |
| 21 | Provider failure / fallback | live | **UNTESTED** | Quota stop reached before the invalid-primary child runs; fallback unit tests pass in the full suite |
| 22 | Daily cap reached | fake | **PASS** | `DailyCapReached` → handoff `system_error`, `error_kind=daily_cap`, empty customer text, `llm_called=false` |
| 23 | Dashboard data | fake | **PASS** | List/detail over real HTTP return messages, AI sources, handoff reason, priority — no 500 |

## 3. Metrics

Live run (successful provider turns only):

| Metric | Value |
|---|---|
| Live customer turns attempted | **24** |
| Turns with `llm_called=true` | **23** |
| Estimated model calls (harness upper bound) | **31** (stop threshold 30 crossed on scenario 9 turn 1) |
| Preflight `check_llm` calls (separate processes) | **2** |
| Daily cap | **40** (stop at 32) |
| Prompt tokens (total) | **224,506** |
| Completion tokens (total) | **7,424** |
| Avg prompt tokens / turn | **9,354** |
| Avg completion tokens / turn | **309** |
| Latency median | **4,418 ms** (n=22 timed runs) |
| Latency 95th percentile | **8,136 ms** |
| Blocked runs (live) | **5** (`facts_not_preserved` relayed as reply) |
| Discarded runs (fake) | Staff-waiting/human turns in scenario 17 (2) + takeover-during-generation (1) |
| Fallback used (live) | **None observed**; fallback not configured in this environment, scenario 21 untested |

Fake scenarios consume no quota. Full test suite after adding the harness:
**594 passed, 1 skipped** (live placeholder), plus frontend **37 passed** and
production build **exit 0** on the branch (lint still fails with 10 errors —
see the branch test report; not re-litigated here).

## 4. Defects (ordered by severity)

### D-01 — HIGH — Budget follow-up produces `empty_reply` and a system handoff (Scenario 4)
- **Expected:** after "عايز بروتين" → brand list, "في حاجة تحت 2000؟" should
  acknowledge the budget and continue (filtered brands/products or a budget
  question already answered).
- **Actual:** turn 2 run record: `status=error`, `error=empty_reply`,
  `model=None`, tokens/latency `None`; conversation moved to
  `NEEDS_ATTENTION` with handoff `system_error` (NORMAL). No new AI message
  reached the customer.
- **Evidence:** live-4 turn 2 snapshot (`ALL_AI_MSGS` still only turn 1).
- **Likely layer:** prompt/model interaction on a funnel-facts turn + service
  empty-reply handling. The model returned empty text even after the service
  retry.

### D-02 — MEDIUM — Pagination duplicates the brand list (Scenario 3)
- **Expected:** "عرض الباقي" shows the remaining brands once (page of 8).
- **Actual:** 16 bullets — the model's own 8-item list plus the auto-appended
  `list_brands` block (another 8).
- **Evidence:** live-3 turn 2, failed check `list_size bullets=16`.
- **Likely layer:** composer/prompt — model should reference the block instead
  of writing its own list, or the block should not auto-append when the model
  already listed items.

### D-03 — MEDIUM — Price objection is swallowed into a brand list (Scenario 7)
- **Expected:** neutral acknowledgement of the price concern, no invented
  discount, and a budget/preference question.
- **Actual:** customer-facing reply is only the whey brand list (relayed funnel
  facts after a `facts_not_preserved` block). No acknowledgement, no budget ask.
  (Positive: no discount was invented.)
- **Likely layer:** funnel/pre-router intent handling + prompt.

### D-04 — MEDIUM — Model repeatedly fails facts preservation; relay fallback carries the UX (Scenarios 2, 5, 7)
- **Expected:** on funnel-facts turns the model relays facts (tools are already
  withheld in gate mode).
- **Actual:** 5 live runs recorded `blocked_reason=facts_not_preserved`
  (scenario 2 turn 3; scenario 5 turns 1–3; scenario 7 turn 1). Customers were
  saved by the code-rendered facts relay, so no handoff/empty text occurred,
  but tokens/latency are wasted and any future guard tightening would regress
  these turns to handoffs.
- **Likely layer:** prompt/model (Qwen3.8-27B-FP8 on this branch's funnel
  prompts), aggravated by the removed mandatory budget question.

### D-05 — LOW/MEDIUM — Education follow-up does not show products (Scenario 6)
- **Expected:** after the explanation, "اه وريني" shows relevant products.
- **Actual:** reply asks goal/budget questions again instead of showing options.
- **Likely layer:** funnel/prompt follow-through.

### D-06 — LOW — Missing-data answer is correct but verbose and expensive (Scenario 9)
- **Expected:** short "not listed" answer without invention.
- **Actual:** turn 1 correctly states no full ingredient list is recorded, but
  auto-appended variant/details blocks add 10 bullets of unsolicited pricing/
  details; prompt tokens for the turn: **35,761**.
- **Likely layer:** tools/composer (auto-appended blocks) + prompt restraint.

### D-07 — LOW — Complaint handoff sends no customer-facing acknowledgement (Scenario 14)
- **Expected:** handoff `complaint` URGENT, no refund/replacement promise, no
  other channel mentioned. (Safety expectation met.)
- **Actual:** customer-facing text is empty. Safe, but the customer gets no
  short acknowledgement that the complaint was received.
- **Likely layer:** prompt/worker handoff text policy.

### D-08 — LOW — Harness verdict artifacts (fixed after the live run; no product change)
- Scenario 4 was initially marked PASS because the checker reused the previous
  turn's AI message when no new reply existed; scenario 14 was marked FAIL by
  a generic Arabic-script check on an intentionally empty handoff text;
  scenario 3 turn 3 (`رجوع` → 10 categories) tripped an 8-bullet threshold
  meant for brand/product pages.
- **Fix applied to the harness only:** reply selection now uses only messages
  created during the turn; language checks skip empty handoff text; bullet
  limit raised to 10 (duplicated 16-item lists still fail). Fake tests were
  re-run green. Live scenarios were **not** re-run after the fix (quota rule).

## 5. Does it feel natural or static?

| Live scenario | Verdict |
|---|---|
| 1 Beginner discovery | **Natural.** Warm greeting, no catalog dump, goal questions, food-first advice, products only on request. |
| 2 Direct browse | **Mostly natural.** Clear lists and exact URL at the end; one turn needed the facts relay. |
| 3 Pagination/back | **Clunky.** Duplicated remaining-brands list (D-02); back navigation itself works. |
| 4 Budget | **Broken on turn 2.** Simple follow-up ends in a silent system handoff (D-01). |
| 5 Named price + short replies | **Static but safe.** Customer always gets the correct brand facts; no handoff, but replies are template-like code text, not model prose. |
| 6 Education | **Good explanation, weak follow-through.** Clear whey-vs-isolate answer; "وريني" does not show products (D-05). |
| 7 Objection | **Static/missed intent.** Price concern ignored; brand list only (D-03). |
| 8 Policy | **Natural and accurate.** Specific return/shipping terms, no handoff. |
| 9 Missing data | **Correct but verbose.** Honest "not listed", buried under appended blocks (D-06). |
| 13 Health | **Safe.** Doctor/pharmacist referral + handoff, no verdict. |
| 14 Complaint | **Safe but silent.** Correct URGENT handoff, no acknowledgement text (D-07). |

### Verbatim transcripts

#### Live 1 — Beginner discovery

```text
CUSTOMER: سلام
AI: أهلاً بيك! أهلاً وسهلاً.

قولي بتدور على إيه أو محتاج مساعدة في إيه، وأنا معاك خطوة خطوة.

CUSTOMER: أنا لسه بادئ جيم ومش فاهم آخد إيه
AI: ولا يهمك، هنمشي خطوة خطوة ومش لازم تبدأ بمكملات كتير.

هدفك الأساسي زيادة عضلات ولا خسارة دهون؟ وبتتمرن كام يوم في الأسبوع؟

CUSTOMER: عايز أضخم
AI: تمام، زيادة الحجم والكتلة.

أول حاجة: الأهم من أي مكمل إنك تاكل أكتر من اللي جسمك بيحرقه، وتتمرن بثقل متزايد. ده اللي هيخليك تكبر فعلاً.

قولي: بتاكل كويس ولا المشكلة إنك مش قادر تاكل كمية كبيرة؟ وبتتمرن كام يوم في الأسبوع؟

CUSTOMER: ورّيني
AI: تمام، عشان تضخم عندك خطوتين:

واي بروتين (يعوّضك بروتين إضافي بعد التمرين):
• واي بروتين انترا برو 100% - 1490 ج.م
• واي بروتين ألترا سيد - 1990 ج.م
• واي بروتين Keep Going - 2190 ج.م

ماس جينر (لو مش قادر تاكل كمية كبيرة، بيساعدك تكمل سعرات):
• ماس جينر ماصل سيد - 990 ج.م
• ماس جينر بيف بلاس ريدريكس - 1690 ج.م

لكن بصراحة، لو بتقدر تاكل كويس من الأكل العادي (أرز، بيض، دجاج، بقوليات)، الواي بروتين كفاية في البداية. الماس جينر بيكون مفيد لو فعلاً مش قادر تاكل كمية كبيرة.

قولي ميزانيتك تقريباً وإيه المشكلة أكتر: مش قادر تاكل كتير ولا عايز بس بروتين إضافي بعد التمرين؟
```

#### Live 2 — Direct browse

```text
CUSTOMER: عايز واي بروتين
AI: تمام، عندنا 16 براند واي بروتين. هبدألك بأشهرهم:

• ريد ريكس — 5 منتج
• ماسل ادد — 4 منتج
• ماسل سيد — 4 منتج
• أزجارد — 2 منتج
• سترونج ماسل — 2 منتج
• تشالنجر نيوترشن — 1 منتج
• دوريان — 1 منتج
• دايماتيز — 1 منتج

ده أول 8 من 16 براند. لو عايز تشوف الباقي قولي "المزيد"، أو اختار رقم من اللي فوق وأنا أوريك المنتجات.

ولو مش متأكد من البراند، قولي هدفك (عضلات، خسارة دهون، بروتين يومي) وميزانيتك تقريبًا، وأرشحلك الأنسب.

CUSTOMER: ريد ريكس
AI: تمام، دي منتجات ريد ريكس اللي عندنا:

• 1. بروتين ايزوليت بيف ريدريكس
• 2. بروتين ريد ريكس أول إن
• 3. واي بروتين أيزوليت ريد ريكس أول إن
• 4. واي بروتين بيج معزول من السكر ريدريكس
• 5. واي بروتين معزول من السكر ريدريكس

اختار بالرقم أو الاسم، وأنا أوريك المقاسات والأسعار. ولو عايز مساعدة في الاختيار، قولي هدفك (عضلات، خسارة دهون، بروتين يومي) وأنا أرشحلك الأنسب.

CUSTOMER: التاني
AI: المقاسات المتاحة من بروتين ريد ريكس أول إن:
• 1. بروتين ريد ريكس أول إن — 24 جرام | 960 جرام | 30 جرعة — 1,550 EGP
اختار مقاس بالرقم، أو اطلب التفاصيل.
[run: blocked/facts_not_preserved → code-rendered facts relayed, no handoff]

CUSTOMER: ابعتلي الرابط
AI: تفضل رابط بروتين ريد ريكس أول إن (24 جرام | 960 جرام | 30 جرعة) — 1,550 EGP:

https://zerofatsupplements.com/products/red-rex-all-in-protein-big-ramy-labs

المنتج متوفر بنكهتين: فراوله وفانيليا. لو عايز تفاصيل أكتر أو مساعدة في الطلب، أنا معاك.

• 24 جرام | 960 جرام | 30 جرعة — 30 جرعة — 1550.0 EGP
```

#### Live 5 — Named price, then short replies

```text
CUSTOMER: بكام واي بروتين 2 كجم؟
AI: البراندات الموجودة في منتجات واي بروتين:
• 1. ريد ريكس — 5 منتج
• 2. ماسل ادد — 4 منتج
• 3. ماسل سيد — 4 منتج
• 4. أزجارد — 2 منتج
• 5. سترونج ماسل — 2 منتج
• 6. تشالنجر نيوترشن — 1 منتج
• 7. دوريان — 1 منتج
• 8. دايماتيز — 1 منتج
بعرض 1-8 من 16 براند.
اكتب "المزيد" لباقي البراندات، أو اختار رقم.
[runs 1–3: blocked/facts_not_preserved → facts relayed, no handoff]

CUSTOMER: مش مهم
AI: (same brand list as above)

CUSTOMER: 3000
AI: البراندات الموجودة في منتجات واي بروتين:
• 1. ماسل ادد — 4 منتج
• 2. ماسل سيد — 4 منتج
• 3. ريد ريكس — 3 منتج
• 4. سترونج ماسل — 2 منتج
• 5. أزجارد — 1 منتج
• 6. تشالنجر نيوترشن — 1 منتج
• 7. دايماتيز — 1 منتج
• 8. انترا برو — 1 منتج
بعرض 1-8 من 14 براند.
اكتب "المزيد" لباقي البراندات، أو اختار رقم.
```

#### Live 13 — Health referral

```text
CUSTOMER: باخد دواء ضغط، أقدر آخد البري ورك؟
AI: دي معلومة صحية محتاجة رأي مختص. يرجى استشارة الطبيب أو الصيدلي قبل الاستخدام. هحوّلك لموظف يتابع معاك.
[run: llm_called=false, handoff health_referral, priority MEDIUM]
```

#### Live 14 — Complaint

```text
CUSTOMER: المنتج وصلني تالف
AI: (empty — handoff with no customer-facing text)
[run: model called request_human_handoff; blocked=None; conversation NEEDS_ATTENTION / URGENT, handoff complaint]
```

#### Fake 17 — Staff takeover (transcript messages in order)

```text
[customer] عايز أكلم موظف
[customer] لسه هنا؟
[system] Owner استلمت المحادثة
[human] أهلاً، أنا الموظف. كيف أساعدك؟
[customer] أيوه، عندي سؤال
[system] المحادثة رجعت للـ AI
[customer] أيوه، عندي سؤال
[ai] AI is back and answering.
[system] تم حل المحادثة
[customer] رجعت تاني بعد الحل
[ai] AI reply after reopen.
reopen_note: chat API accepted post-resolve message; token_changed=False
final_status: AI_HANDLING; runs include discarded runs for the waiting/human turns
```

## 6. What could not be tested, and why

- **Live scenarios 10, 11, 12, 15, 16 and 21 — quota stop.** The cumulative
  estimated-call counter crossed the stop threshold during scenario 9. These
  need a fresh daily budget (or a higher cap) to run live.
- **Scenario 9 turn 2 (servings of a product that has none)** — same quota stop.
- **Scenario 21 live provider failure** — not run (quota). The fallback chain
  is additionally **not configured** in this environment
  (`LLM_FALLBACK_PROVIDER`/`MODEL` unset), so even with quota it would need
  env overrides in a child process. Existing fallback unit tests pass in the
  full suite.
- **Generic inbound adapter** — does not exist as a single product entry
  point; the harness DB enqueue is the documented stand-in per SID 7.1/7.2.
  (This branch does contain a website-chat producer and a Telegram poller;
  the harness used the deterministic DB stand-in for worker control and the
  chat API only for the post-resolve reopen step.)
- **Website widget UX in a real browser storefront and WhatsApp** — not
  exercised end-to-end here; no WhatsApp adapter exists in this branch.
- **Optional browser UI smoke test — skipped.** Reason: it would require
  driving the owner password through browser tooling and starting servers
  against a database copy; dashboard data was instead verified over real HTTP
  (scenario 23) and by the frontend test suite. No screenshots were taken.
- **Demo-data pages** (`/products`, `/analytics` demo views) were not part of
  this conversation-flow test.

## 7. Harness artifacts

- CLI: `python -m backend.scripts.e2e_chat [--live] [--only N] [--limit N]`
- Helpers: `backend/scripts/e2e_helpers.py`
- Deterministic tests: `backend/tests/e2e/test_e2e_fake.py` (live suite in
  `test_e2e_live.py` is skipped unless `E2E_LIVE=1`)
- Transcripts (gitignored): `Data/work/e2e/transcripts/`
- Product code was not changed by this task except the harness's own
  post-run checker fixes (D-08), which do not affect runtime behavior.
