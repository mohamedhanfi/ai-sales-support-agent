"use client";

import { useEffect, useRef, useState } from "react";

import { MessageText } from "@/components/MessageText";
import { PriorityBadge, StatusBadge } from "@/components/badges";
import { ArrowRightIcon, SendIcon } from "@/components/icons";
import {
  CHANNEL_LABEL,
  REASON_LABEL,
  type Conversation,
  type Message,
} from "@/lib/types";
import { formatClock, formatDateTime } from "@/lib/time";
import { SAVED_REPLIES } from "@/lib/saved-replies";

interface ConversationPaneProps {
  conversation: Conversation | null;
  onBack: () => void;
  onAssign: (id: number, userId?: number) => void;
  onReturnToAi: (id: number) => void;
  onResolve: (id: number) => void;
  onSend: (id: number, text: string) => void;
  onNote: (id: number, text: string) => void;
}

function MessageRow({ message }: { message: Message }) {
  if (message.sender === "system") {
    return (
      <p className="mx-auto max-w-[85%] rounded-md border border-line bg-surface px-2.5 py-1 text-center text-[12px] text-muted">
        {message.text}
      </p>
    );
  }

  if (message.isInternal) {
    return (
      <div className="flex justify-center">
        <div className="w-full max-w-[85%] rounded-xl border border-dashed border-warn bg-warn-bg px-3 py-2 text-sm leading-relaxed">
          <p className="mb-1 text-[11px] font-semibold text-warn">
            ملاحظة داخلية — العميل مش بيشوفها
          </p>
          <p className="whitespace-pre-wrap">{message.text}</p>
          <p className="mt-1 text-[11px] text-muted">
            <time dateTime={message.at} title={formatDateTime(message.at)}>
              {formatClock(message.at)}
            </time>
          </p>
        </div>
      </div>
    );
  }

  const fromCustomer = message.sender === "customer";
  const senderLabel =
    message.sender === "ai" ? "الـ AI" : message.sender === "human" ? "موظف" : "";

  return (
    <div className={`flex ${fromCustomer ? "justify-start" : "justify-end"}`}>
      <div
        className={`max-w-[85%] rounded-xl px-3 py-2 text-sm leading-relaxed ${
          fromCustomer
            ? "border border-line bg-surface"
            : message.sender === "ai"
              ? "bg-ai-bg"
              : "bg-soft"
        }`}
      >
        {message.sender === "ai" ? (
          <MessageText text={message.text} />
        ) : (
          <p className="whitespace-pre-wrap">{message.text}</p>
        )}
        <p className="mt-1 text-[11px] text-muted">
          <time dateTime={message.at} title={formatDateTime(message.at)}>
            {formatClock(message.at)}
          </time>
          {senderLabel ? ` • ${senderLabel}` : ""}
        </p>
        {message.status === "failed" && (
          <p
            className="mt-1 rounded-md bg-bad-bg px-2 py-1 text-[11px] font-medium text-bad"
            title={message.deliveryError ?? undefined}
          >
            فشل الإرسال
            {message.deliveryError ? `: ${message.deliveryError}` : ""}
          </p>
        )}
        {message.sources && message.sources.length > 0 && (
          <details className="mt-1 text-[12px] text-muted">
            <summary className="cursor-pointer">
              مصادر الرد ({message.sources.length})
            </summary>
            <ul className="mt-1 list-disc space-y-0.5 ps-4">
              {message.sources.map((source) => (
                <li key={source}>{source}</li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  );
}

export function ConversationPane({
  conversation,
  onBack,
  onAssign,
  onReturnToAi,
  onResolve,
  onSend,
  onNote,
}: ConversationPaneProps) {
  const [draft, setDraft] = useState(() => {
    if (typeof window === "undefined" || !conversation) return "";
    try {
      return window.localStorage.getItem(`inbox-draft-${conversation.id}`) ?? "";
    } catch {
      return "";
    }
  });
  const [armed, setArmed] = useState<"return" | "resolve" | null>(null);
  const [composerMode, setComposerMode] = useState<"reply" | "note">("reply");
  const [messageQuery, setMessageQuery] = useState("");
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!conversation) return;
    const key = `inbox-draft-${conversation.id}`;
    try {
      if (draft) window.localStorage.setItem(key, draft);
      else window.localStorage.removeItem(key);
    } catch {
      /* storage unavailable: draft stays in memory only */
    }
  }, [draft, conversation]);

  useEffect(() => {
    if (!armed) {
      return;
    }

    const timer = setTimeout(() => setArmed(null), 3000);
    return () => clearTimeout(timer);
  }, [armed]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [conversation?.id, conversation?.messages.length]);

  if (!conversation) {
    return (
      <section className="flex flex-1 items-center justify-center px-6 py-10 text-center text-sm text-muted">
        اختار محادثة من القايمة عشان تشوف تفاصيلها
      </section>
    );
  }

  const outsideWindow =
    conversation.channel === "whatsapp" && !conversation.withinServiceWindow;
  const canReply = conversation.status === "HUMAN_HANDLING" && !outsideWindow;
  const resolved = conversation.status === "RESOLVED";
  const canNote = !resolved;
  const composerDisabled =
    composerMode === "note" ? !canNote : !canReply;
  const queryTerm = messageQuery.trim().toLowerCase();
  const visibleMessages = queryTerm
    ? conversation.messages.filter((m) =>
        m.text.toLowerCase().includes(queryTerm),
      )
    : conversation.messages;

  const note = resolved
    ? "المحادثة مقفولة. لو العميل كتب خلال 24 ساعة بتتفتح تاني."
    : outsideWindow
      ? "عدّى أكتر من 24 ساعة على آخر رسالة من العميل، فواتساب مش هيسمح برد نصي عادي."
      : conversation.status !== "HUMAN_HANDLING"
        ? "استلم المحادثة الأول عشان ترد. الـ AI بيتوقف أول ما تستلمها."
        : "";

  const confirm = (action: "return" | "resolve") => {
    if (armed !== action) {
      setArmed(action);
      return;
    }

    setArmed(null);
    if (action === "return") {
      onReturnToAi(conversation.id);
    } else {
      onResolve(conversation.id);
    }
  };

  const submit = () => {
    if (composerDisabled || !draft.trim()) {
      return;
    }

    if (composerMode === "note") {
      onNote(conversation.id, draft);
    } else {
      onSend(conversation.id, draft);
    }
    setDraft("");
  };

  const buttonBase =
    "rounded-lg px-3 py-1.5 text-[13px] transition-colors disabled:cursor-not-allowed disabled:opacity-60";

  return (
    <section className="flex min-h-0 flex-1 flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-line bg-surface px-4 py-3">
        <button
          type="button"
          onClick={onBack}
          className={`${buttonBase} flex items-center gap-1 border border-line lg:hidden`}
          aria-label="رجوع إلى قائمة المحادثات"
        >
          <ArrowRightIcon className="size-4 rotate-180" />
          رجوع
        </button>

        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold">
            {conversation.customerName}
          </h2>
          <p className="truncate text-[12px] text-muted">
            {CHANNEL_LABEL[conversation.channel]}، {conversation.customerRef}
          </p>
        </div>

        <StatusBadge status={conversation.status} />
        {conversation.status === "NEEDS_ATTENTION" && (
          <PriorityBadge priority={conversation.priority} />
        )}
        {conversation.handoffReason && (
          <span
            className="inline-flex items-center rounded-full bg-warn-bg px-2.5 py-0.5 text-xs font-medium text-warn"
            title="سبب تحويل المحادثة لموظف"
          >
            {REASON_LABEL[conversation.handoffReason]}
          </span>
        )}

        <div className="ms-auto flex flex-wrap gap-2">
          {!resolved &&
            (conversation.status === "HUMAN_HANDLING" ? (
              <button
                type="button"
                onClick={() => onReturnToAi(conversation.id)}
                className={`${buttonBase} border border-line hover:bg-bg`}
              >
                إرجاع للـ AI
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onAssign(conversation.id)}
                className={`${buttonBase} bg-accent text-accent-ink hover:opacity-90`}
              >
                استلام المحادثة
              </button>
            ))}

          {!resolved && (
            <button
              type="button"
              onClick={() => confirm("resolve")}
              className={`${buttonBase} ${
                armed === "resolve"
                  ? "bg-warn-bg text-warn ring-1 ring-warn"
                  : "border border-line hover:bg-bg"
              }`}
            >
              {armed === "resolve" ? "اضغط تاني للتأكيد" : "حل المحادثة"}
            </button>
          )}
        </div>
      </header>

      <div className="flex items-center gap-2 border-b border-line bg-surface px-4 py-2">
        <input
          type="search"
          value={messageQuery}
          onChange={(event) => setMessageQuery(event.target.value)}
          placeholder="ابحث في نص المحادثة"
          aria-label="البحث في نص المحادثة"
          className="w-52 rounded-lg border border-line bg-bg px-2.5 py-1.5 text-[13px] placeholder:text-muted"
        />
        {queryTerm ? (
          <span className="text-[12px] text-muted">
            {visibleMessages.length} رسالة مطابقة
          </span>
        ) : null}
      </div>

      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto bg-bg px-4 py-4">
        {visibleMessages.length === 0 && queryTerm ? (
          <p className="py-8 text-center text-sm text-muted">
            مفيش رسائل مطابقة للبحث ده
          </p>
        ) : (
          visibleMessages.map((message) => (
            <MessageRow key={message.id} message={message} />
          ))
        )}
        <div ref={endRef} />
      </div>

      <div className="border-t border-line bg-surface px-4 py-3">
        {composerMode === "reply" && note && (
          <p
            className={`mb-2 rounded-lg px-2.5 py-1.5 text-[12px] ${
              outsideWindow ? "bg-warn-bg text-warn" : "bg-bg text-muted"
            }`}
          >
            {note}
          </p>
        )}

        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setComposerMode("reply")}
            aria-pressed={composerMode === "reply"}
            className={`rounded-full border px-2.5 py-0.5 text-[12px] ${
              composerMode === "reply"
                ? "border-ink bg-ink text-bg"
                : "border-line text-muted hover:bg-bg"
            }`}
          >
            رد للعميل
          </button>
          <button
            type="button"
            onClick={() => setComposerMode("note")}
            aria-pressed={composerMode === "note"}
            className={`rounded-full border px-2.5 py-0.5 text-[12px] ${
              composerMode === "note"
                ? "border-warn bg-warn-bg text-warn"
                : "border-line text-muted hover:bg-bg"
            }`}
          >
            ملاحظة داخلية
          </button>
          {composerMode === "note" ? (
            <span className="text-[11px] text-warn">
              العميل مش بيشوف الملاحظة دي
            </span>
          ) : (
            <details className="relative text-[12px] text-muted">
              <summary className="cursor-pointer rounded-full border border-line px-2.5 py-0.5 hover:bg-bg">
                ردود جاهزة
              </summary>
              <div className="absolute bottom-full start-0 z-10 mt-1 w-72 space-y-1 rounded-xl border border-line bg-surface p-2 shadow-lg">
                {SAVED_REPLIES.map((reply) => (
                  <button
                    key={reply.id}
                    type="button"
                    onClick={() =>
                      setDraft((prev) => (prev.trim() ? `${prev}\n${reply.text}` : reply.text))
                    }
                    className="block w-full rounded-lg px-2 py-1.5 text-start hover:bg-bg"
                  >
                    <span className="block font-medium text-fg">{reply.label}</span>
                    <span className="block truncate text-[11px]">{reply.text}</span>
                  </button>
                ))}
              </div>
            </details>
          )}
        </div>

        <form
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
          className="flex items-end gap-2"
        >
          <textarea
            id="inbox-reply"
            rows={2}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                submit();
              }
            }}
            disabled={composerDisabled}
            placeholder={
              composerMode === "note" ? "اكتب ملاحظة داخلية للفريق" : "اكتب ردك"
            }
            aria-label="نص الرد"
            className="min-h-11 flex-1 resize-none rounded-lg border border-line bg-bg px-3 py-2 text-sm placeholder:text-muted disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={composerDisabled || !draft.trim()}
            className={`${buttonBase} flex items-center gap-1.5 bg-accent text-accent-ink hover:opacity-90`}
          >
            <SendIcon className="size-4" />
            {composerMode === "note" ? "حفظ الملاحظة" : "إرسال"}
          </button>
        </form>
      </div>
    </section>
  );
}
