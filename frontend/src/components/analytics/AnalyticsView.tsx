"use client";

import { useMemo, useState } from "react";

import { analyticsSnapshots } from "@/lib/demo-data";
import { REASON_LABEL } from "@/lib/types";

const CHART_WIDTH = 560;
const CHART_HEIGHT = 190;
const BASELINE = 165;
const PLOT_HEIGHT = 140;
const PADDING_X = 20;

export function AnalyticsView() {
  const [range, setRange] = useState<"7d" | "30d">("7d");
  const snapshot = analyticsSnapshots[range];

  const { aiTotal, humanTotal, total, todayTotal, bars } =
    useMemo(() => {
      const ai = snapshot.daily.reduce((sum, day) => sum + day.ai, 0);
      const human = snapshot.daily.reduce((sum, day) => sum + day.human, 0);
      const max = Math.max(...snapshot.daily.map((day) => day.ai + day.human));
      const count = snapshot.daily.length;
      const slot = (CHART_WIDTH - PADDING_X * 2) / count;
      const width = Math.min(44, slot * 0.62);

      return {
        aiTotal: ai,
        humanTotal: human,
        total: ai + human,
        todayTotal: snapshot.daily.at(-1)!.ai + snapshot.daily.at(-1)!.human,
        bars: snapshot.daily.map((day, index) => {
          const heightAi = (day.ai / max) * PLOT_HEIGHT;
          const heightHuman = (day.human / max) * PLOT_HEIGHT;
          const x = PADDING_X + index * slot + (slot - width) / 2;

          return {
            ...day,
            index,
            x,
            width,
            heightAi,
            heightHuman,
            yAi: BASELINE - heightAi,
            yHuman: BASELINE - heightAi - heightHuman,
          };
        }),
      };
    }, [snapshot]);

  const maxReason = Math.max(...snapshot.reasons.map((reason) => reason.count));
  const aiOnlyRatio = Math.round((aiTotal / total) * 100);
  const labelEvery = range === "7d" ? 1 : 5;

  return (
    <div className="h-full overflow-y-auto px-4 pb-20 pt-5 lg:px-6 lg:pb-6">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold">التحليلات</h1>
            <p className="mt-0.5 text-[13px] text-muted">
              {range === "7d" ? "آخر 7 أيام" : "آخر 30 يومًا"} (بيانات
              تجريبية).
            </p>
          </div>

          <div className="flex gap-1 rounded-full border border-line bg-surface p-1">
            {(
              [
                ["7d", "آخر 7 أيام"],
                ["30d", "آخر 30 يومًا"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setRange(value)}
                aria-pressed={range === value}
                className={`rounded-full px-3 py-1 text-[12px] transition-colors ${
                  range === value
                    ? "bg-ink text-bg"
                    : "text-muted hover:bg-bg"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </header>

        <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {[
            [todayTotal, "محادثات اليوم"],
            [total, "إجمالي المحادثات"],
            [`${aiOnlyRatio}%`, "اتحلت بالـ AI بدون موظف"],
            [humanTotal, "احتاجت موظف"],
            [`${snapshot.aiFirstResponseSeconds} ث`, "وسيط أول رد من الـ AI"],
            [
              `${snapshot.humanFirstResponseMinutes} د`,
              "وسيط رد الموظف بعد التحويل",
            ],
          ].map(([value, label]) => (
            <div
              key={String(label)}
              className="rounded-xl border border-line bg-surface p-3"
            >
              <p className="text-xl font-semibold">{value}</p>
              <p className="mt-0.5 text-[12px] leading-snug text-muted">
                {label}
              </p>
            </div>
          ))}
        </div>

        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="rounded-xl border border-line bg-surface p-4">
            <h2 className="text-sm font-semibold">المحادثات اليومية</h2>
            <svg
              viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
              width="100%"
              role="img"
              aria-label="المحادثات اليومية مقسمة بين الـ AI والموظف"
              className="mt-2"
            >
              <line
                x1={PADDING_X}
                y1={BASELINE}
                x2={CHART_WIDTH - PADDING_X}
                y2={BASELINE}
                stroke="var(--ln)"
              />
              {bars.map((bar) => (
                <g key={bar.index}>
                  <rect
                    x={bar.x}
                    y={bar.yAi}
                    width={bar.width}
                    height={bar.heightAi}
                    rx={3}
                    fill="var(--ac)"
                    opacity={0.9}
                  />
                  <rect
                    x={bar.x}
                    y={bar.yHuman}
                    width={bar.width}
                    height={bar.heightHuman}
                    rx={3}
                    fill="var(--ai)"
                    opacity={0.85}
                  />
                  {range === "7d" && (
                    <text
                      x={bar.x + bar.width / 2}
                      y={bar.yHuman - 6}
                      textAnchor="middle"
                      fontSize="11"
                      fill="var(--mu)"
                    >
                      {bar.ai + bar.human}
                    </text>
                  )}
                  {(bar.index % labelEvery === 0 ||
                    bar.index === bars.length - 1) && (
                    <text
                      x={bar.x + bar.width / 2}
                      y={BASELINE + 16}
                      textAnchor="middle"
                      fontSize="11"
                      fill="var(--mu)"
                    >
                      {bar.label}
                    </text>
                  )}
                </g>
              ))}
            </svg>

            <div className="mt-1 flex flex-wrap items-center gap-4 text-[12px] text-muted">
              <span className="flex items-center gap-1.5">
                <i className="size-2.5 rounded-sm bg-accent" />
                اتحلت بالـ AI
              </span>
              <span className="flex items-center gap-1.5">
                <i className="size-2.5 rounded-sm bg-ai" />
                احتاجت موظف
              </span>
            </div>
          </div>

          <div className="rounded-xl border border-line bg-surface p-4">
            <h2 className="text-sm font-semibold">أسباب التحويل لموظف</h2>
            <ul className="mt-3 space-y-2">
              {snapshot.reasons.map(({ reason, count }) => (
                <li key={reason}>
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <span>{REASON_LABEL[reason]}</span>
                    <b>{count}</b>
                  </div>
                  <div className="mt-1 h-2 overflow-hidden rounded-full bg-bg">
                    <div
                      className="h-full rounded-full bg-accent"
                      style={{ width: `${(count / maxReason) * 100}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <p className="mt-4 text-[11px] text-muted">
          الأرقام أعلاه توضيحية للعرض فقط، وليست قياسًا حقيقيًا.
        </p>
      </div>
    </div>
  );
}
