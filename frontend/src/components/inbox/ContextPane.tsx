"use client";

import { useEffect, useState } from "react";

import {
  getCustomerConversations,
  type BackendConversation,
  type StaffUser,
} from "@/lib/api";
import { formatRelative } from "@/lib/time";
import {
  CHANNEL_LABEL,
  PRIORITY_HINT,
  PRIORITY_LABEL,
  REASON_LABEL,
  STATUS_LABEL,
  type Conversation,
} from "@/lib/types";

const QUICK_TAGS = ["VIP", "متابعة دفع", "شكوى مكررة", "عميل جديد"];

export function ContextPane({
  conversation,
  users = [],
  onAssign,
  onTags,
  onSelectConversation,
}: {
  conversation: Conversation | null;
  users?: StaffUser[];
  onAssign?: (id: number, userId?: number) => void;
  onTags?: (id: number, tags: string[]) => void;
  onSelectConversation?: (id: number) => void;
}) {
  const [assignState, setAssignState] = useState<{
    convId: number | null;
    userId: string;
  }>({ convId: null, userId: "" });
  const assignUserId =
    conversation && assignState.convId === conversation.id
      ? assignState.userId
      : "";
  const [newTag, setNewTag] = useState("");
  const [history, setHistory] = useState<BackendConversation[]>([]);

  const customerId = conversation?.customerId;
  useEffect(() => {
    if (!customerId) return;
    let active = true;
    getCustomerConversations(customerId)
      .then((rows) => {
        if (active) setHistory(rows);
      })
      .catch(() => {
        if (active) setHistory([]);
      });
    return () => {
      active = false;
    };
  }, [customerId]);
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
        <h3 className="text-[13px] font-semibold">وسوم المحادثة</h3>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {[...QUICK_TAGS, ...(conversation.tags ?? []).filter((t) => !QUICK_TAGS.includes(t))].map(
            (tag) => {
              const active = (conversation.tags ?? []).includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  aria-pressed={active}
                  disabled={!onTags}
                  onClick={() => {
                    const current = conversation.tags ?? [];
                    const next = active
                      ? current.filter((t) => t !== tag)
                      : [...current, tag];
                    onTags?.(conversation.id, next);
                  }}
                  className={`rounded-full border px-2.5 py-0.5 text-[12px] ${
                    active
                      ? "border-ink bg-ink text-bg"
                      : "border-line text-muted hover:bg-bg"
                  }`}
                >
                  {tag}
                </button>
              );
            },
          )}
        </div>
        {onTags ? (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const tag = newTag.trim();
              if (!tag) return;
              const current = conversation.tags ?? [];
              if (!current.includes(tag)) {
                onTags(conversation.id, [...current, tag]);
              }
              setNewTag("");
            }}
            className="mt-2 flex items-center gap-1.5"
          >
            <input
              value={newTag}
              onChange={(event) => setNewTag(event.target.value)}
              placeholder="وسم جديد"
              aria-label="وسم جديد"
              maxLength={30}
              className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-2 py-1.5 text-[13px]"
            />
            <button
              type="submit"
              disabled={!newTag.trim()}
              className="rounded-lg border border-line px-2.5 py-1.5 text-[13px] hover:bg-bg disabled:opacity-60"
            >
              إضافة
            </button>
          </form>
        ) : null}
      </div>

      <div>
        <h3 className="text-[13px] font-semibold">محادثات العميل السابقة</h3>
        {history.length === 0 ? (
          <p className="mt-1 text-[12px] text-muted">لا سجل محادثات متاح</p>
        ) : (
          <ul className="mt-1.5 space-y-1">
            {history.map((row) => {
              const current = row.id === conversation.id;
              return (
                <li key={row.id}>
                  <button
                    type="button"
                    disabled={current || !onSelectConversation}
                    onClick={() => onSelectConversation?.(row.id)}
                    className={`block w-full rounded-md border border-line px-2 py-1.5 text-start text-[12px] ${
                      current ? "bg-soft" : "hover:bg-bg"
                    }`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-medium">
                        {STATUS_LABEL[row.status as keyof typeof STATUS_LABEL] ??
                          row.status}
                        {current ? " · الحالية" : ""}
                      </span>
                      <span className="text-muted">
                        {formatRelative(row.updated_at)}
                      </span>
                    </span>
                    <span className="block truncate text-muted">
                      {row.last_message_preview ?? "لا توجد رسائل"}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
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

    </aside>
  );
}
