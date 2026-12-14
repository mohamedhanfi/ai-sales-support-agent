"use client";

import { useState } from "react";

import { MessageText } from "@/components/MessageText";
import { SendIcon } from "@/components/icons";
import {
  devReply,
  type DevReply,
  type DevSender,
  type FunnelStage,
  type FunnelState,
} from "@/lib/api";

type ChatEntry = {
  id: string;
  sender: DevSender;
  text: string;
  reply?: DevReply;
};

const LABELS: Record<string, string> = {
  reply: "رد",
  handoff: "تحويل لموظف",
  customer_request: "طلب العميل",
  complaint: "شكوى",
  health_referral: "إحالة صحية",
  missing_information: "معلومة ناقصة",
  repeated_misunderstanding: "سوء فهم متكرر",
  needs_authority: "يحتاج صلاحية موظف",
  unsupported_message: "رسالة غير مدعومة",
  system_error: "خطأ في النظام",
  price_not_grounded: "سعر غير موجود في بيانات الأدوات",
  medical_claim: "ادعاء علاجي",
  rate_limit: "تجاوز حد الطلبات",
  timeout: "انتهت المهلة",
  server_error: "خطأ من المزود",
  connection: "انقطاع الاتصال",
  client_error: "طلب مرفوض",
  max_tool_rounds: "تجاوز عدد جولات الأدوات",
  empty_reply: "رد فارغ",
  daily_cap: "تجاوز السقف اليومي",
};

const ACTIONS: Record<string, string> = {
  reply: "رد",
  handoff: "تحويل",
};

const STAGES: Record<FunnelStage, string> = {
  discover: "استكشاف",
  category: "اختيار براند",
  brand: "اختيار منتج",
  budget: "تصفح بالميزانية",
  product: "اختيار مقاس",
  details: "تفاصيل",
};

function label(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return LABELS[value] ? `${LABELS[value]} (${value})` : value;
}

let sequence = 0;

function makeId(prefix: string): string {
  sequence += 1;
  return `${prefix}-${Date.now()}-${sequence}`;
}

function DetailRow({ name, value }: { name: string; value: string }) {
  return (
    <div className="flex gap-2">
      <dt className="min-w-24 shrink-0 text-muted">{name}</dt>
      <dd className="min-w-0 break-words">{value}</dd>
    </div>
  );
}

function ReplyDetails({ reply }: { reply: DevReply }) {
  const [open, setOpen] = useState(false);
  const [raw, setRaw] = useState(false);
  const [funnel, setFunnel] = useState(false);

  return (
    <div className="mt-2 border-t border-line pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setOpen((current) => !current)}
          aria-expanded={open}
          className="rounded-full border border-line px-2.5 py-0.5 text-[11px] text-muted hover:bg-bg"
        >
          {open ? "إخفاء التفاصيل" : "عرض التفاصيل"}
        </button>
        <span className="rounded-full bg-bg px-2 py-0.5 text-[10px] text-muted">
          {ACTIONS[reply.action] ?? reply.action}
          {reply.handoff_reason
            ? ` — ${LABELS[reply.handoff_reason] ?? reply.handoff_reason}`
            : ""}
        </span>
        <span className="rounded-full bg-bg px-2 py-0.5 text-[10px] text-muted">
          {STAGES[reply.stage] ?? reply.stage}
        </span>
        <span className="rounded-full bg-bg px-2 py-0.5 text-[10px] text-muted">
          {reply.llm_called ? "موديل" : "مسار أكواد"}
        </span>
      </div>

      {open ? (
        <div className="mt-2 space-y-2 rounded-lg bg-bg/70 p-2.5 text-[11px] leading-relaxed">
          <dl className="space-y-1">
            <DetailRow
              name="القرار"
              value={label(reply.action)}
            />
            <DetailRow
              name="التحويل"
              value={
                reply.handoff_reason
                  ? label(reply.handoff_reason)
                  : "لا يوجد تحويل"
              }
            />
            <DetailRow
              name="حجب الرد"
              value={reply.blocked_reason ? label(reply.blocked_reason) : "لا"}
            />
            {reply.error_kind ? (
              <DetailRow name="نوع الخطأ" value={label(reply.error_kind)} />
            ) : null}
            <DetailRow name="اللغة" value={reply.language} />
            <DetailRow
              name="المرحلة"
              value={
                STAGES[reply.stage]
                  ? `${STAGES[reply.stage]} (${reply.stage})`
                  : reply.stage
              }
            />
            <DetailRow
              name="استدعاء الموديل"
              value={reply.llm_called ? "نعم" : "لا — مسار الأكواد"}
            />
            <DetailRow name="الموديل" value={reply.model ?? "—"} />
            {reply.fallback_used ? (
              <DetailRow
                name="النموذج البديل"
                value={`نعم (${reply.primary_error ?? "خطأ غير معروف"})`}
              />
            ) : null}
            <DetailRow
              name="الزمن"
              value={
                reply.latency_ms === null ? "—" : `${reply.latency_ms} ms`
              }
            />
            <DetailRow
              name="التوكنز"
              value={`${reply.prompt_tokens ?? 0} / ${
                reply.completion_tokens ?? 0
              }`}
            />
          </dl>

          <div>
            <p className="font-semibold text-muted">
              استدعاءات الأدوات ({reply.tool_calls.length})
            </p>
            {reply.tool_calls.length === 0 ? (
              <p className="text-muted">لا توجد استدعاءات.</p>
            ) : (
              <ul className="mt-1 space-y-1.5">
                {reply.tool_calls.map((call, index) => (
                  <li
                    key={`${call.tool}-${index}`}
                    className="rounded-md border border-line bg-surface p-2"
                  >
                    <p className="font-semibold">{call.tool}</p>
                    <p className="break-all text-muted" dir="ltr">
                      {JSON.stringify(call.arguments)}
                    </p>
                    <p className="break-all text-muted" dir="ltr">
                      source: {JSON.stringify(call.source)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setRaw((current) => !current)}
              aria-expanded={raw}
              className="rounded-full border border-line px-2.5 py-0.5 text-[11px] text-muted hover:bg-surface"
            >
              {raw ? "إخفاء JSON" : "JSON خام"}
            </button>
            <button
              type="button"
              onClick={() => setFunnel((current) => !current)}
              aria-expanded={funnel}
              className="rounded-full border border-line px-2.5 py-0.5 text-[11px] text-muted hover:bg-surface"
            >
              {funnel ? "إخفاء حالة الـ Funnel" : "حالة الـ Funnel"}
            </button>
          </div>
          {raw ? (
            <pre
              dir="ltr"
              className="max-h-64 overflow-auto rounded-md bg-surface p-2 text-[10px]"
            >
              {JSON.stringify(reply, null, 2)}
            </pre>
          ) : null}
          {funnel ? (
            <pre
              dir="ltr"
              className="max-h-64 overflow-auto rounded-md bg-surface p-2 text-[10px]"
            >
              {JSON.stringify(reply.funnel_state, null, 2)}
            </pre>
          ) : null}

          {reply.action === "handoff" ? (
            <p className="rounded-md bg-warn-bg px-2 py-1 text-[10px] text-warn">
              التحويل معروض فقط. لا يوجد تنفيذ أو تغيير حالة في هذه الصفحة.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function Playground() {
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [funnelState, setFunnelState] = useState<FunnelState | null>(null);

  const send = async () => {
    const text = draft.trim();
    if (!text || busy) {
      return;
    }

    const customer: ChatEntry = {
      id: makeId("you"),
      sender: "customer",
      text,
    };
    const history = [...entries, customer];
    setEntries(history);
    setDraft("");
    setError(null);
    setBusy(true);

    try {
      const reply = await devReply(
        history
          // A handoff reply has no text; sending it would fail validation.
          .filter((entry) => entry.text.trim().length > 0)
          .map((entry) => ({ sender: entry.sender, text: entry.text })),
        funnelState,
      );
      setFunnelState(reply.funnel_state);
      setEntries((current) => [
        ...current,
        {
          id: makeId("ai"),
          sender: "ai",
          text: reply.text,
          reply,
        },
      ]);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "تعذر الاتصال بالخادم",
      );
    } finally {
      setBusy(false);
    }
  };

  const reset = () => {
    setEntries([]);
    setDraft("");
    setError(null);
    setFunnelState(null);
  };

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-3xl flex-col px-4 py-6">
      <header className="flex flex-wrap items-start gap-3 border-b border-line pb-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-lg font-semibold">ساحة تجربة الـ AI</h1>
          <p className="mt-1 text-xs text-muted">
            أداة تطوير لتجربة <code dir="ltr">POST /api/dev/reply</code>. لا
            تحفظ محادثات ولا تغيّر أي حالة.
          </p>
        </div>
        <button
          type="button"
          onClick={reset}
          disabled={busy || entries.length === 0}
          className="rounded-full border border-line px-3 py-1.5 text-xs text-muted hover:bg-surface disabled:opacity-50"
        >
          محادثة جديدة
        </button>
      </header>

      <p className="mt-3 rounded-lg border border-warn/40 bg-warn-bg px-3 py-2 text-[11px] leading-relaxed text-warn">
        صفحة تطوير فقط — ليست واجهة المرحلة 4/5. تعمل عندما يكون{" "}
        <code dir="ltr">APP_ENV=development</code> على الخادم، ويجب إزالتها أو
        تعطيلها قبل أي نشر.
      </p>

      <section
        aria-label="المحادثة"
        className="mt-4 min-h-64 flex-1 space-y-3 rounded-xl border border-line bg-surface p-3"
      >
        {entries.length === 0 ? (
          <div className="grid h-full min-h-56 place-items-center px-4 text-center">
            <div>
              <p className="text-sm font-medium">ابدأ بسؤال العميل</p>
              <p className="mt-1 text-xs text-muted">
                مثال: «بكام واي بروتين 2 كجم؟» أو «عايز أتكلم مع موظف».
              </p>
            </div>
          </div>
        ) : null}

        {entries.map((entry) =>
          entry.sender === "customer" ? (
            <div key={entry.id} className="flex justify-start">
              <div className="max-w-[85%] rounded-xl border border-line bg-bg px-3 py-2 text-sm leading-relaxed">
                <p className="whitespace-pre-wrap">{entry.text}</p>
              </div>
            </div>
          ) : (
            <div key={entry.id} className="flex justify-end">
              <div className="max-w-[90%] rounded-xl bg-ai-bg px-3 py-2 text-sm leading-relaxed">
                {entry.text ? (
                  <MessageText text={entry.text} />
                ) : (
                  <p className="text-muted">
                    لا يوجد رد نصي — القرار تحويل لموظف.
                  </p>
                )}
                {entry.reply ? <ReplyDetails reply={entry.reply} /> : null}
              </div>
            </div>
          ),
        )}

        {busy ? (
          <p className="text-xs text-muted">جارٍ تشغيل الـ agent…</p>
        ) : null}
      </section>

      {error ? (
        <div
          role="alert"
          className="mt-3 rounded-lg border border-bad/40 bg-bad-bg px-3 py-2 text-xs leading-relaxed text-bad"
        >
          <p className="font-semibold">تعذر الحصول على رد</p>
          <p className="mt-1 break-words" dir="auto">
            {error}
          </p>
        </div>
      ) : null}

      <form
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
        className="mt-3 flex items-center gap-2"
      >
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="اكتب رسالة العميل"
          aria-label="رسالة العميل"
          className="min-w-0 flex-1 rounded-full border border-line bg-surface px-4 py-2.5 text-sm placeholder:text-muted"
        />
        <button
          type="submit"
          disabled={busy || !draft.trim()}
          className="flex items-center gap-1.5 rounded-full bg-accent px-4 py-2.5 text-sm text-accent-ink disabled:opacity-50"
        >
          <SendIcon className="size-4" />
          إرسال
        </button>
      </form>
    </main>
  );
}
