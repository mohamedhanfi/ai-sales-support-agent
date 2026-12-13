"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  getAnalyticsSummary,
  listBlockedReplies,
  listKnowledgeGaps,
  reviewBlockedReply,
  type AnalyticsSummary,
  type BlockedReply,
  type KnowledgeGap,
} from "@/lib/api";
import { formatDateTime, formatRelative } from "@/lib/time";
import {
  REASON_LABEL,
  STATUS_LABEL,
  type ConversationStatus,
  type HandoffReason,
} from "@/lib/types";

const RANGES: { days: number; label: string }[] = [
  { days: 7, label: "7 أيام" },
  { days: 30, label: "30 يومًا" },
  { days: 90, label: "90 يومًا" },
];

const SENDER_LABEL: Record<string, string> = {
  customer: "العميل",
  ai: "الـ AI",
  human: "موظف",
  system: "النظام",
};

const BLOCKED_REASON_LABEL: Record<string, string> = {
  facts_not_preserved: "معلومات الرد اتغيرت عن المصدر",
  price_not_grounded: "السعر غير مؤكد من البيانات",
  url_in_model_words: "رابط منتج بدون مصدر بيانات",
  markdown_in_model_words: "تنسيق غير مسموح في الرد",
  availability_claim: "ادعاء توفر مخزون غير مؤكد",
  handoff_claim_without_tool: "وعد بتحويل بدون إجراء فعلي",
  unknown_product_or_brand: "منتج أو براند غير معروف",
  medical_claim: "ادعاء طبي",
};

const REVIEW_STATUS_LABEL: Record<string, string> = {
  pending: "بانتظار المراجعة",
  reviewed: "تمت مراجعتها",
  action_needed: "محتاجة إصلاح",
};

function StatCard({
  label,
  value,
  sub,
  alert,
}: {
  label: string;
  value: number;
  sub?: string;
  alert?: boolean;
}) {
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <p className="text-[12px] text-muted">{label}</p>
      <p
        className={`mt-1 text-2xl font-semibold ${alert ? "text-bad" : ""}`}
      >
        {value}
      </p>
      {sub ? <p className="mt-0.5 text-[12px] text-muted">{sub}</p> : null}
    </div>
  );
}

export function AnalyticsView() {
  const [rangeDays, setRangeDays] = useState(30);
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [blocked, setBlocked] = useState<BlockedReply[]>([]);
  const [gaps, setGaps] = useState<KnowledgeGap[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.all([
      getAnalyticsSummary(rangeDays),
      listBlockedReplies(rangeDays),
      listKnowledgeGaps(rangeDays),
    ])
      .then(([nextSummary, nextBlocked, nextGaps]) => {
        if (!active) return;
        setSummary(nextSummary);
        setBlocked(nextBlocked);
        setGaps(nextGaps);
        setError(null);
      })
      .catch(() => {
        if (active) {
          setError("تعذّر تحميل التحليلات. تأكد من اتصال الخادم وحاول تاني.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [rangeDays, refreshNonce]);

  const maxReasonCount = summary
    ? Math.max(0, ...summary.handoffs_by_reason.map((row) => row.count))
    : 0;

  return (
    <section className="min-h-0 flex-1 overflow-y-auto bg-bg px-4 py-4">
      <div className="mx-auto max-w-5xl space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-lg font-semibold">التحليلات</h1>
          <span className="text-[12px] text-muted">
            بيانات حقيقية من محادثات المتجر
          </span>
          <div className="ms-auto flex items-center gap-1.5">
            {RANGES.map(({ days, label }) => {
              const active = rangeDays === days;
              return (
                <button
                  key={days}
                  type="button"
                  onClick={() => setRangeDays(days)}
                  aria-pressed={active}
                  className={`rounded-full border px-2.5 py-1 text-[12px] ${
                    active
                      ? "border-ink bg-ink text-bg"
                      : "border-line bg-surface text-muted hover:bg-soft"
                  }`}
                >
                  {label}
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => setRefreshNonce((n) => n + 1)}
              className="rounded-full border border-line bg-surface px-2.5 py-1 text-[12px] text-muted hover:bg-soft"
            >
              تحديث
            </button>
          </div>
        </div>

        {error ? (
          <div className="rounded-xl border border-line bg-warn-bg px-4 py-3 text-sm text-warn">
            {error}{" "}
            <button type="button" onClick={() => setRefreshNonce((n) => n + 1)} className="font-medium underline">
              حاول تاني
            </button>
          </div>
        ) : null}

        {loading && !summary ? (
          <p className="py-16 text-center text-sm text-muted">جارٍ تحميل التحليلات…</p>
        ) : summary ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <StatCard label="محادثات في الفترة" value={summary.conversations_total} />
              <StatCard
                label="تحتاج تدخل دلوقتي"
                value={summary.needs_attention_now}
                alert={summary.needs_attention_now > 0}
              />
              <StatCard
                label="عاجل بانتظار الرد"
                value={summary.urgent_waiting}
                alert={summary.urgent_waiting > 0}
              />
              <StatCard label="تم حلّها في الفترة" value={summary.resolved_in_range} />
              <StatCard
                label="تشغيلات الـ AI"
                value={summary.ai_runs_total}
                sub={
                  summary.avg_ai_latency_ms != null
                    ? `متوسط زمن الرد ${(summary.avg_ai_latency_ms / 1000).toFixed(1)} ثانية`
                    : undefined
                }
              />
              <StatCard
                label="ردود محجوبة في الفترة"
                value={summary.blocked_total}
                alert={summary.blocked_total > 0}
                sub={
                  summary.blocked_previous_total > 0
                    ? `الفترة السابقة: ${summary.blocked_previous_total} (${summary.blocked_total > summary.blocked_previous_total ? "+" : ""}${Math.round(((summary.blocked_total - summary.blocked_previous_total) / summary.blocked_previous_total) * 100)}%)`
                    : undefined
                }
              />
              <StatCard
                label="تقييمات الموظفين لردود الـ AI"
                value={summary.feedback_up + summary.feedback_down}
                sub={`صح: ${summary.feedback_up} · غلط: ${summary.feedback_down}`}
              />
            </div>

            <div className="grid gap-3 lg:grid-cols-2">
              <div className="rounded-xl border border-line bg-surface p-4">
                <h2 className="text-sm font-semibold">حالات المحادثات في الفترة</h2>
                <ul className="mt-2 space-y-1 text-sm">
                  {(Object.keys(STATUS_LABEL) as ConversationStatus[]).map((status) => (
                    <li key={status} className="flex items-center justify-between">
                      <span>{STATUS_LABEL[status]}</span>
                      <span className="font-medium">{summary.by_status[status] ?? 0}</span>
                    </li>
                  ))}
                </ul>
                <h3 className="mt-4 text-sm font-semibold">الرسائل حسب المرسل</h3>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {Object.entries(summary.messages_by_sender).map(([sender, count]) => (
                    <span
                      key={sender}
                      className="rounded-full border border-line bg-bg px-2.5 py-0.5 text-[12px]"
                    >
                      {SENDER_LABEL[sender] ?? sender}: {count}
                    </span>
                  ))}
                  {Object.keys(summary.messages_by_sender).length === 0 ? (
                    <span className="text-[12px] text-muted">لا رسائل في الفترة</span>
                  ) : null}
                </div>
              </div>

              <div className="rounded-xl border border-line bg-surface p-4">
                <h2 className="text-sm font-semibold">أسباب التحويل لموظف</h2>
                {summary.handoffs_by_reason.length === 0 ? (
                  <p className="mt-2 text-[13px] text-muted">لا تحويلات في الفترة دي</p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {summary.handoffs_by_reason.map(({ reason, count }) => (
                      <li key={reason}>
                        <div className="flex items-center justify-between text-[13px]">
                          <span>
                            {REASON_LABEL[reason as HandoffReason] ?? reason}
                          </span>
                          <span className="font-medium">{count}</span>
                        </div>
                        <div className="mt-1 h-2 overflow-hidden rounded-full bg-soft">
                          <div
                            className="h-full rounded-full bg-accent"
                            style={{
                              width: `${maxReasonCount > 0 ? Math.max(8, (count / maxReasonCount) * 100) : 0}%`,
                            }}
                          />
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            <div className="rounded-xl border border-line bg-surface p-4">
              <h2 className="text-sm font-semibold">
                ردود الـ AI المحجوبة — محتاجة مراجعة
              </h2>
              {blocked.length === 0 ? (
                <p className="mt-2 text-[13px] text-muted">
                  مفيش ردود محجوبة في الفترة دي
                </p>
              ) : (
                <ul className="mt-2 divide-y divide-line">
                  {blocked.map((item) => (
                    <li
                      key={item.id}
                      className="flex flex-wrap items-center gap-2 py-2.5 text-[13px]"
                    >
                      <span className="font-medium">
                        {item.customer_name ?? `عميل ${item.conversation_id}`}
                      </span>
                      <span className="rounded-full bg-warn-bg px-2 py-0.5 text-[11px] font-medium text-warn">
                        {BLOCKED_REASON_LABEL[item.blocked_reason ?? ""] ??
                          item.blocked_reason ??
                          item.status}
                      </span>
                      {item.blocked_reason ? (
                        <span dir="ltr" className="text-[11px] text-muted">
                          {item.blocked_reason}
                        </span>
                      ) : null}
                      <span
                        className="text-[11px] text-muted"
                        title={formatDateTime(item.created_at)}
                      >
                        {formatRelative(item.created_at)}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          item.review_status === "action_needed"
                            ? "bg-bad-bg text-bad"
                            : item.review_status === "reviewed"
                              ? "bg-soft text-muted"
                              : "bg-warn-bg text-warn"
                        }`}
                      >
                        {REVIEW_STATUS_LABEL[item.review_status] ??
                          item.review_status}
                      </span>
                      {item.review_status !== "reviewed" ? (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await reviewBlockedReply(item.id, "reviewed");
                              setRefreshNonce((n) => n + 1);
                            } catch {
                              /* keep the list as-is on failure */
                            }
                          }}
                          className="rounded-lg border border-line px-2 py-0.5 text-[11px] hover:bg-soft"
                        >
                          تمت المراجعة
                        </button>
                      ) : null}
                      {item.review_status !== "action_needed" ? (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await reviewBlockedReply(item.id, "action_needed");
                              setRefreshNonce((n) => n + 1);
                            } catch {
                              /* keep the list as-is on failure */
                            }
                          }}
                          className="rounded-lg border border-bad/40 px-2 py-0.5 text-[11px] text-bad hover:bg-bad-bg"
                        >
                          محتاجة إصلاح
                        </button>
                      ) : null}
                      {item.trigger_preview ? (
                        <span className="w-full truncate text-muted">
                          {item.trigger_preview}
                        </span>
                      ) : null}
                      <Link
                        href={`/inbox?conversation=${item.conversation_id}`}
                        className="ms-auto rounded-lg bg-accent px-2.5 py-1 text-[12px] font-medium text-accent-ink hover:opacity-90"
                      >
                        فتح المحادثة
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-xl border border-line bg-surface p-4">
              <h2 className="text-sm font-semibold">فجوات معرفية</h2>
              <p className="mt-1 text-[12px] text-muted">
                أسئلة وصلت لموظف لأن المعلومة مش متوفرة — حوّلها لسياسة أو سؤال شائع جديد
              </p>
              {gaps.length === 0 ? (
                <p className="mt-2 text-[13px] text-muted">
                  لا فجوات معرفية مسجلة في الفترة دي
                </p>
              ) : (
                gaps.map((gap) => (
                  <div key={gap.reason} className="mt-2">
                    <p className="text-[13px]">
                      <span className="font-medium">
                        {REASON_LABEL[gap.reason as HandoffReason] ?? gap.reason}
                      </span>{" "}
                      — {gap.count} مرة
                    </p>
                    <ul className="mt-1 list-disc space-y-1 ps-5 text-[13px] text-muted">
                      {gap.examples.map((example) => (
                        <li key={example}>{example}</li>
                      ))}
                    </ul>
                  </div>
                ))
              )}
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}
