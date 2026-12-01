"use client";

import { useEffect, useRef, useState } from "react";

import { MessageText } from "@/components/MessageText";
import { SendIcon } from "@/components/icons";
import {
  createChatSession,
  sendChatMessage,
  pollChatMessages,
  type ChatMessage,
} from "@/lib/api";

type ChatEntry = {
  id: string;
  from: "customer" | "ai" | "staff" | "system";
  text: string;
};

export function WidgetChat() {
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [lastId, setLastId] = useState(0);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    let cancelled = false;
    createChatSession("Guest")
      .then((s) => {
        if (cancelled) return;
        setToken(s.session_token);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "تعذر بدء الجلسة");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!token) return;
    const poll = async () => {
      try {
        const res = await pollChatMessages(token, lastId);
        if (res.messages.length > 0) {
          setMessages((prev) => {
            const ids = new Set(prev.map((m) => m.id));
            const next = [...prev];
            for (const m of res.messages) {
              const key = String(m.id);
              if (ids.has(key)) continue;
              ids.add(key);
              const from =
                m.sender_type === "customer"
                  ? "customer"
                  : m.sender_type === "human"
                    ? "staff"
                    : m.sender_type === "system"
                      ? "system"
                      : "ai";
              next.push({ id: key, from, text: m.content });
            }
            return next;
          });
          const maxId = Math.max(...res.messages.map((m) => m.id), lastId);
          setLastId(maxId);
        }
      } catch {
        /* ignore transient poll errors */
      }
    };
    poll();
    pollRef.current = setInterval(poll, 2000);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [token, lastId]);

  const send = async () => {
    const text = draft.trim();
    if (!text || busy || !token) return;
    setDraft("");
    setError(null);
    setBusy(true);
    try {
      const m = await sendChatMessage(token, text);
      setMessages((prev) => [
        ...prev,
        { id: String(m.id), from: "customer", text: m.content },
      ]);
      setLastId((prev) => Math.max(prev, m.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر إرسال الرسالة");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-3 py-4">
      <header className="border-b border-line pb-3">
        <h1 className="text-base font-semibold">محادثة المتجر</h1>
        <p className="mt-1 text-xs text-muted">
          ردود AI + تحويل لموظف عند الحاجة.
        </p>
      </header>

      <section className="mt-3 min-h-64 flex-1 space-y-2 overflow-y-auto rounded-xl border border-line bg-surface p-3">
        {messages.length === 0 ? (
          <p className="text-center text-xs text-muted">ابدأ المحادثة...</p>
        ) : null}
        {messages.map((m) => (
          <div
            key={m.id}
            className={
              m.from === "customer"
                ? "flex justify-start"
                : m.from === "system"
                  ? "flex justify-center"
                  : "flex justify-end"
            }
          >
            <div
              className={
                m.from === "customer"
                  ? "max-w-[85%] rounded-xl border border-line bg-bg px-3 py-2 text-sm"
                  : m.from === "system"
                    ? "rounded-full bg-warn-bg px-3 py-1 text-[11px] text-warn"
                    : m.from === "staff"
                      ? "max-w-[90%] rounded-xl bg-accent/10 border border-accent/30 px-3 py-2 text-sm"
                      : "max-w-[90%] rounded-xl bg-ai-bg px-3 py-2 text-sm"
              }
            >
              {m.from === "staff" ? (
                <p className="mb-0.5 text-[10px] font-semibold text-accent">موظف</p>
              ) : null}
              {m.from === "ai" ? <MessageText text={m.text} /> : m.text}
            </div>
          </div>
        ))}
        {busy ? <p className="text-xs text-muted">جارٍ الإرسال…</p> : null}
      </section>

      {error ? (
        <div
          role="alert"
          className="mt-2 rounded-lg border border-bad/40 bg-bad-bg px-3 py-2 text-xs text-bad"
        >
          {error}
        </div>
      ) : null}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
        className="mt-2 flex items-center gap-2"
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="اكتب رسالتك"
          aria-label="رسالة"
          className="min-w-0 flex-1 rounded-full border border-line bg-surface px-4 py-2.5 text-sm"
          disabled={!token}
        />
        <button
          type="submit"
          disabled={busy || !draft.trim() || !token}
          className="rounded-full bg-accent px-4 py-2.5 text-sm text-accent-ink disabled:opacity-50"
        >
          إرسال
        </button>
      </form>
    </main>
  );
}
