"use client";

import {
  CHANNEL_LABEL,
  PRIORITY_HINT,
  PRIORITY_LABEL,
  REASON_LABEL,
  type Conversation,
} from "@/lib/types";

export function ContextPane({
  conversation,
}: {
  conversation: Conversation | null;
}) {
  if (!conversation) {
    return (
      <aside className="w-full border-s border-line bg-surface p-4">
        <p className="text-[13px] text-muted">
          اختار محادثة عشان تشوف سبب التحويل ومصادر الـ AI.
        </p>
      </aside>
    );
  }

  const sources = (conversation.aiSources && conversation.aiSources.length > 0
    ? conversation.aiSources
    : conversation.messages.flatMap((message) => message.sources ?? []))
    .slice(-4)
    .reverse();

  return (
    <aside className="flex w-full min-h-0 flex-col gap-5 overflow-y-auto border-s border-line bg-surface p-4 text-sm">
      <div>
        <h3 className="text-[13px] font-semibold">سبب التحويل</h3>
        {conversation.handoffReason ? (
          <>
            <p className="mt-1">{REASON_LABEL[conversation.handoffReason]}</p>
            <p className="mt-0.5 text-[12px] text-muted">
              الأولوية {PRIORITY_LABEL[conversation.priority]}:{" "}
              {PRIORITY_HINT[conversation.priority]}
            </p>
          </>
        ) : (
          <p className="mt-1 text-[12px] text-muted">
            مفيش تحويل. الـ AI بيرد لوحده.
          </p>
        )}
      </div>

      <div>
        <h3 className="text-[13px] font-semibold">العميل</h3>
        <p className="mt-1">{conversation.customerName}</p>
        <p className="text-[12px] text-muted">
          {CHANNEL_LABEL[conversation.channel]}، {conversation.customerRef}
        </p>
        {conversation.assignee && (
          <p className="mt-0.5 text-[12px] text-muted">
            المسؤول: {conversation.assignee}
          </p>
        )}
      </div>

      <div>
        <h3 className="text-[13px] font-semibold">
          آخر مصادر استخدمها الـ AI
        </h3>
        {sources.length > 0 ? (
          <ul className="mt-1.5 space-y-1">
            {sources.map((source) => (
              <li
                key={source}
                className="rounded-md border border-line bg-bg px-2 py-1 text-[12px]"
              >
                {source}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-[12px] text-muted">
            مفيش ردود من الـ AI استخدمت بيانات المتجر.
          </p>
        )}
      </div>

      <p className="mt-auto rounded-md bg-warn-bg px-2 py-1 text-[11px] text-warn">
        المحادثات والردود من الخادم (المنتجات والتحليلات لا تزال تجريبية).
      </p>
    </aside>
  );
}
