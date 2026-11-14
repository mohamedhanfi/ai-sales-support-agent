"use client";

import { useState } from "react";

import { MessageText } from "@/components/MessageText";
import { SendIcon } from "@/components/icons";
import { demoStore } from "@/lib/demo-data";

type ChatMessage = {
  id: string;
  from: "customer" | "ai" | "system";
  text: string;
  at: string;
};

let sequence = 0;

function makeMessage(
  from: ChatMessage["from"],
  text: string,
): ChatMessage {
  sequence += 1;
  return {
    id: `w-${Date.now()}-${sequence}`,
    from,
    text,
    at: new Date().toLocaleTimeString("ar-EG", {
      hour: "2-digit",
      minute: "2-digit",
    }),
  };
}

const initialMessages: ChatMessage[] = [
  makeMessage("customer", "عندكم واي بروتين؟"),
  makeMessage(
    "ai",
    "أيوه، واي بروتين 2 كجم موجود في الكتالوج. تحب أقولك تفاصيله؟",
  ),
];

function demoReply(text: string): ChatMessage {
  const normalized = text.trim();

  if (normalized.includes("موظف")) {
    return makeMessage(
      "system",
      "تم تحويلك لموظف. هذه محادثة تجريبية، لذلك لن يرد موظف فعلي.",
    );
  }

  if (normalized.includes("شحن") || normalized.includes("توصيل")) {
    return makeMessage(
      "ai",
      "رد تجريبي: مدة الشحن بتظهر من سياسة المتجر في النسخة النهائية، ومش بنخترع مواعيد.",
    );
  }

  if (
    normalized.includes("سعر") ||
    normalized.includes("كام") ||
    normalized.includes("بكم")
  ) {
    return makeMessage(
      "ai",
      "رد تجريبي: السعر بييجي من بيانات المنتج في النسخة النهائية، ومش بنخترع أسعار.",
    );
  }

  return makeMessage(
    "ai",
    "رد تجريبي ثابت. في النسخة النهائية الرد هييجي من الـ AI اعتمادًا على بيانات المتجر.",
  );
}

export function WidgetChat() {
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [draft, setDraft] = useState("");

  const send = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) {
      return;
    }

    setMessages((current) => [...current, makeMessage("customer", trimmed)]);
    setDraft("");

    window.setTimeout(() => {
      setMessages((current) => [...current, demoReply(trimmed)]);
    }, 600);
  };

  return (
    <div className="mx-auto flex h-dvh w-full max-w-md flex-col border-x border-line bg-surface">
      <h1 className="sr-only">المحادثة</h1>
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <span
          aria-hidden="true"
          className="grid size-9 place-items-center rounded-full bg-soft text-sm font-semibold text-accent"
        >
          ◈
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">{demoStore.name}</p>
          <p className="text-[11px] text-muted">{demoStore.tagline}</p>
        </div>
        <span className="rounded-full bg-warn-bg px-2 py-0.5 text-[10px] text-warn">
          تجريبي
        </span>
      </header>

      <p className="border-b border-line bg-warn-bg/60 px-4 py-1.5 text-center text-[11px] text-warn">
        واجهة تجريبية — الردود ثابتة وليست من الـ AI.
      </p>

      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto bg-bg px-3 py-3">
        {messages.map((message) =>
          message.from === "system" ? (
            <p
              key={message.id}
              className="mx-auto max-w-[90%] rounded-md border border-line bg-surface px-2.5 py-1 text-center text-[11px] text-muted"
            >
              {message.text}
            </p>
          ) : (
            <div
              key={message.id}
              className={`flex ${
                message.from === "customer" ? "justify-start" : "justify-end"
              }`}
            >
              <div
                className={`max-w-[85%] rounded-xl px-3 py-2 text-sm leading-relaxed ${
                  message.from === "customer"
                    ? "border border-line bg-surface"
                    : "bg-ai-bg"
                }`}
              >
                {message.from === "ai" ? (
                  <MessageText text={message.text} />
                ) : (
                  <p className="whitespace-pre-wrap">{message.text}</p>
                )}
                <p className="mt-1 text-[10px] text-muted">{message.at}</p>
              </div>
            </div>
          ),
        )}
      </div>

      <div className="flex flex-wrap gap-1.5 border-t border-line px-3 py-2">
        {["السعر كام؟", "الشحن بياخد قد إيه؟", "عايز موظف"].map((chip) => (
          <button
            key={chip}
            type="button"
            onClick={() => send(chip)}
            className="rounded-full border border-line px-2.5 py-0.5 text-[11px] text-muted hover:bg-bg"
          >
            {chip}
          </button>
        ))}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          send(draft);
        }}
        className="flex items-center gap-2 border-t border-line px-3 py-2.5"
      >
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="اكتب رسالتك"
          aria-label="نص الرسالة"
          className="min-w-0 flex-1 rounded-full border border-line bg-bg px-3 py-2 text-sm placeholder:text-muted"
        />
        <button
          type="submit"
          disabled={!draft.trim()}
          aria-label="إرسال"
          className="grid size-9 shrink-0 place-items-center rounded-full bg-accent text-accent-ink disabled:opacity-50"
        >
          <SendIcon className="size-4" />
        </button>
      </form>
    </div>
  );
}
