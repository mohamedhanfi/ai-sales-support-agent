"use client";

import { useState } from "react";

import type { StaffUser } from "@/lib/api";
import {
  CHANNEL_LABEL,
  PRIORITY_HINT,
  PRIORITY_LABEL,
  REASON_LABEL,
  type Conversation,
} from "@/lib/types";

export function ContextPane({
  conversation,
  users = [],
  onAssign,
}: {
  conversation: Conversation | null;
  users?: StaffUser[];
  onAssign?: (id: number, userId?: number) => void;
}) {
  const [assignState, setAssignState] = useState<{
    convId: number | null;
    userId: string;
  }>({ convId: null, userId: "" });
  const assignUserId =
    conversation && assignState.convId === conversation.id
      ? assignState.userId
      : "";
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

  const assigneeName =
    users.find((u) => String(u.id) === conversation.assignee)?.name ??
    (conversation.assignee ? `موظف #${conversation.assignee}` : null);
  const customerMessages = conversation.messages.filter(
    (m) => m.sender === "customer",
  ).length;
  const aiMessages = conversation.messages.filter(
    (m) => m.sender === "ai",
  ).length;
  const humanMessages = conversation.messages.filter(
    (m) => m.sender === "human" && !m.isInternal,
  ).length;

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
        {assigneeName && (
          <p className="mt-0.5 text-[12px] text-muted">
            المسؤول: {assigneeName}
          </p>
        )}
        <p className="mt-0.5 text-[12px] text-muted">
          محادثات العميل: {conversation.customerConversations ?? "—"} · رسائل
          العميل: {customerMessages} · ردود AI: {aiMessages} · ردود موظفين:{" "}
          {humanMessages}
        </p>
        {users.length > 0 && onAssign ? (
          <div className="mt-2 flex items-center gap-1.5">
            <select
              value={assignUserId}
              onChange={(event) =>
                setAssignState({
                  convId: conversation.id,
                  userId: event.target.value,
                })
              }
              aria-label="اختيار الموظف للإسناد"
              className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-2 py-1.5 text-[13px]"
            >
              <option value="">اختر موظفًا للإسناد</option>
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.name} ({user.email})
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={!assignUserId}
              onClick={() => {
                onAssign(conversation.id, Number(assignUserId));
                setAssignState({ convId: conversation.id, userId: "" });
              }}
              className="rounded-lg bg-accent px-2.5 py-1.5 text-[13px] text-accent-ink disabled:opacity-60"
            >
              إسناد
            </button>
          </div>
        ) : null}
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

    </aside>
  );
}
