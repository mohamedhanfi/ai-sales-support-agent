"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { MessageText } from "@/components/MessageText";
import {
  ChatApiError,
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

type Lang = "ar" | "en";

const COPY = {
  ar: {
    title: "محادثة المتجر",
    subtitle: "اسألنا عن أي منتج، وهنرد عليك فورًا.",
    newChat: "محادثة جديدة",
    langToggle: "EN",
    humanHandling: "موظف بيتابع المحادثة معاك.",
    needsAttention: "تم تحويل المحادثة لموظف — هيرد عليك في أقرب وقت.",
    welcome: "أهلًا بيك 👋",
    welcomeHint: "قولي بتدور على إيه، وأنا أرشحلك الأنسب.",
    chips: ["عايز أضخم", "عايز أخس", "عايز واي بروتين", "عايز كرياتين", "إيه سياسة الشحن؟"],
    orderCta: "عندي استفسار عن طلب",
    orderPlaceholder: "اكتب رقم الطلب",
    orderSend: "إرسال",
    assistantLabel: "مساعد المتجر",
    staffLabel: "موظف",
    typing: "بيكتب…",
    sending: "جارٍ الإرسال…",
    retry: "إعادة المحاولة",
    placeholder: "اكتب رسالتك",
    send: "إرسال",
  },
  en: {
    title: "Store chat",
    subtitle: "Ask us about any product and we'll reply right away.",
    newChat: "New chat",
    langToggle: "عربي",
    humanHandling: "A team member is following up with you.",
    needsAttention: "Your chat was transferred to a team member — they'll reply as soon as possible.",
    welcome: "Welcome 👋",
    welcomeHint: "Tell me what you're looking for and I'll suggest the best fit.",
    chips: ["I want to bulk up", "I want to lose fat", "Whey protein", "Creatine", "Shipping policy?"],
    orderCta: "I have an order question",
    orderPlaceholder: "Enter your order number",
    orderSend: "Send",
    assistantLabel: "Store assistant",
    staffLabel: "Staff",
    typing: "typing…",
    sending: "Sending…",
    retry: "Retry",
    placeholder: "Type your message",
    send: "Send",
  },
} as const;

/** Context-aware follow-up chips after an AI reply (sent as customer text). */
function followUpSuggestions(text: string, lang: Lang): string[] {
  if (lang === "en") {
    if (/https?:\/\//.test(text)) return ["What's the price?", "Thanks"];
    if (/brand|products|sizes|pick|choose/i.test(text)) {
      return ["More", "What's the price?"];
    }
    return ["Thanks", "Tell me more"];
  }
  if (/https?:\/\//.test(text)) return ["عايز أعرف السعر", "تمام، شكراً"];
  if (/براند|منتجات|مقاسات|اختار|اختر/.test(text)) {
    return ["المزيد", "عايز أعرف السعر"];
  }
  return ["تمام، شكراً", "عايز أعرف أكتر"];
}

// The token survives refreshes so a returning customer keeps the same
// conversation. It is removed when the server rejects it.
const STORAGE_KEY = "ai_sales_widget_session_token";

// Polling is a long poll every two seconds; transient failures back off so the
// widget does not hammer a restarting API.
const POLL_INTERVAL_MS = 2000;
const POLL_MAX_BACKOFF_MS = 15000;

function readStoredToken(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeToken(token: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, token);
  } catch {
    // Storage can be blocked (private mode); the session still works in memory.
  }
}

function clearStoredToken(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore storage failures.
  }
}

function entryFromMessage(message: ChatMessage): ChatEntry {
  const from =
    message.sender_type === "customer"
      ? "customer"
      : message.sender_type === "human"
        ? "staff"
        : message.sender_type === "system"
          ? "system"
          : "ai";
  return { id: String(message.id), from, text: message.content };
}

function mergeEntries(previous: ChatEntry[], incoming: ChatMessage[]): ChatEntry[] {
  const seen = new Set(previous.map((entry) => entry.id));
  const next = [...previous];
  for (const message of incoming) {
    const key = String(message.id);
    if (seen.has(key)) continue;
    seen.add(key);
    next.push(entryFromMessage(message));
  }
  return next;
}

export function WidgetChat() {
  const [lang, setLang] = useState<Lang>("ar");
  const [showOrderForm, setShowOrderForm] = useState(false);
  const [orderNumber, setOrderNumber] = useState("");
  const copy = COPY[lang];
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingText, setPendingText] = useState<string | null>(null);
  const [failedText, setFailedText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  // The newest message id lives in a ref: polling must not restart (and reset
  // its backoff) every time a message arrives.
  const lastIdRef = useRef(0);
  const startingRef = useRef(false);
  const scrollRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, pendingText, failedText]);

  const startSession = useCallback(async (): Promise<string | null> => {
    if (startingRef.current) return null;
    startingRef.current = true;
    try {
      const session = await createChatSession("Guest");
      storeToken(session.session_token);
      setMessages([]);
      lastIdRef.current = 0;
      setToken(session.session_token);
      setStatus("AI_HANDLING");
      setPendingText(null);
      setFailedText(null);
      setError(null);
      return session.session_token;
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر بدء الجلسة");
      return null;
    } finally {
      startingRef.current = false;
    }
  }, []);

  // Restore the stored session after hydration, or start a new one.
  useEffect(() => {
    const stored = readStoredToken();
    if (stored) {
      // localStorage is only readable after hydration; the token lives in an
      // external store, so this one-time sync is intentional.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setToken(stored);
    } else {
      void startSession();
    }
  }, [startSession]);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    let failure = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const schedule = (delayMs: number) => {
      if (cancelled) return;
      timer = setTimeout(() => void tick(), delayMs);
    };

    const tick = async () => {
      try {
        const res = await pollChatMessages(token, lastIdRef.current);
        if (cancelled) return;
        failure = 0;
        setStatus(res.status);
        if (res.expired) {
          // Resolved past the reopen window: the next message would start a
          // new conversation anyway, so rotate now and hide the stale history.
          clearStoredToken();
          setToken(null);
          void startSession();
          return;
        }
        if (res.messages.length > 0) {
          lastIdRef.current = Math.max(
            lastIdRef.current,
            ...res.messages.map((message) => message.id),
          );
          setMessages((prev) => mergeEntries(prev, res.messages));
        }
        schedule(POLL_INTERVAL_MS);
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ChatApiError && (e.status === 401 || e.status === 404)) {
          // The stored token is no longer valid; start a fresh conversation.
          clearStoredToken();
          setToken(null);
          setMessages([]);
          lastIdRef.current = 0;
          setStatus("");
          void startSession();
          return;
        }
        // Transient failures back off instead of hammering the API.
        failure += 1;
        const backoff = POLL_INTERVAL_MS * 2 ** Math.min(failure, 3);
        schedule(Math.min(backoff, POLL_MAX_BACKOFF_MS));
      }
    };

    void tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [token, startSession]);

  const send = async (textOverride?: string) => {
    const text = (textOverride ?? draft).trim();
    if (!text || busy) return;

    let activeToken = token;
    if (!activeToken) {
      activeToken = await startSession();
      if (!activeToken) return;
    }

    if (textOverride === undefined) setDraft("");
    setPendingText(text);
    setFailedText(null);
    setError(null);
    setBusy(true);
    try {
      let message: ChatMessage;
      try {
        message = await sendChatMessage(activeToken, text);
      } catch (e) {
        if (e instanceof ChatApiError && (e.status === 401 || e.status === 404)) {
          // Expired token: start a new conversation and resend once.
          clearStoredToken();
          const fresh = await startSession();
          if (!fresh) throw e;
          message = await sendChatMessage(fresh, text);
        } else {
          throw e;
        }
      }

      if (message.session_token) {
        // The previous conversation was resolved outside the reopen window, so
        // the server started a new one. Keep only the message we just sent.
        storeToken(message.session_token);
        setMessages([entryFromMessage(message)]);
        lastIdRef.current = message.id;
        setToken(message.session_token);
        setStatus("AI_HANDLING");
      } else {
        setMessages((prev) => [...prev, entryFromMessage(message)]);
        lastIdRef.current = Math.max(lastIdRef.current, message.id);
      }
      setFailedText(null);
    } catch (e) {
      // Keep the text so the customer can retry without retyping it.
      setFailedText(text);
      setError(e instanceof Error ? e.message : "تعذر إرسال الرسالة");
    } finally {
      setPendingText(null);
      setBusy(false);
    }
  };

  const awaitingReply =
    Boolean(token) &&
    !busy &&
    !pendingText &&
    status === "AI_HANDLING" &&
    messages.length > 0 &&
    messages[messages.length - 1].from === "customer";

  const lastMessage = messages[messages.length - 1];
  const followUps =
    !busy &&
    !pendingText &&
    status === "AI_HANDLING" &&
    lastMessage?.from === "ai"
      ? followUpSuggestions(lastMessage.text, lang)
      : [];

  const submitOrderQuestion = () => {
    const number = orderNumber.trim();
    if (!number || busy) return;
    const text =
      lang === "en"
        ? `I need help with my order #${number}`
        : `عايز أستفسر عن طلبي رقم ${number}`;
    setShowOrderForm(false);
    setOrderNumber("");
    void send(text);
  };

  return (
    <main
      dir={lang === "ar" ? "rtl" : "ltr"}
      lang={lang}
      className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-3 py-4"
    >
      <header className="flex items-start justify-between gap-3 border-b border-line pb-3">
        <div>
          <h1 className="text-base font-semibold">{copy.title}</h1>
          <p className="mt-1 text-xs text-muted">{copy.subtitle}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => setLang((current) => (current === "ar" ? "en" : "ar"))}
            aria-label={lang === "ar" ? "Switch to English" : "التبديل للعربية"}
            className="rounded-full border border-line px-3 py-1.5 text-[11px] text-muted hover:text-fg"
          >
            {copy.langToggle}
          </button>
          <button
            type="button"
            onClick={() => {
              // A shared browser must not continue the previous visitor's
              // conversation. Clearing the stored token starts a fresh session.
              clearStoredToken();
              setToken(null);
              setError(null);
              void startSession();
            }}
            className="rounded-full border border-line px-3 py-1.5 text-[11px] text-muted hover:text-fg"
          >
            {copy.newChat}
          </button>
        </div>
      </header>

      {status === "NEEDS_ATTENTION" || status === "HUMAN_HANDLING" ? (
        <p className="mt-2 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-xs text-accent">
          {status === "HUMAN_HANDLING"
            ? copy.humanHandling
            : copy.needsAttention}
        </p>
      ) : null}

      <section
        ref={scrollRef}
        className="mt-3 min-h-64 flex-1 space-y-2 overflow-y-auto rounded-xl border border-line bg-surface p-3"
      >
        {messages.length === 0 && !pendingText && !failedText ? (
          <div className="grid h-full min-h-56 place-items-center px-4 text-center">
            <div>
              <p className="text-sm font-medium">{copy.welcome}</p>
              <p className="mt-1 text-xs text-muted">{copy.welcomeHint}</p>
              <div className="mt-3 flex flex-wrap justify-center gap-1.5">
                {copy.chips.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => void send(chip)}
                    disabled={!token || busy}
                    className="rounded-full border border-line bg-bg px-3 py-1.5 text-[12px] text-ink transition-colors hover:bg-soft disabled:opacity-50"
                  >
                    {chip}
                  </button>
                ))}
              </div>
              {showOrderForm ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    submitOrderQuestion();
                  }}
                  className="mx-auto mt-3 flex max-w-xs items-center gap-1.5"
                >
                  <input
                    value={orderNumber}
                    onChange={(event) => setOrderNumber(event.target.value)}
                    placeholder={copy.orderPlaceholder}
                    aria-label={copy.orderPlaceholder}
                    inputMode="numeric"
                    dir="ltr"
                    disabled={!token || busy}
                    className="min-w-0 flex-1 rounded-full border border-line bg-bg px-3 py-1.5 text-center text-[12px]"
                  />
                  <button
                    type="submit"
                    disabled={!token || busy || !orderNumber.trim()}
                    className="rounded-full bg-accent px-3 py-1.5 text-[12px] text-accent-ink disabled:opacity-50"
                  >
                    {copy.orderSend}
                  </button>
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowOrderForm(true)}
                  disabled={!token || busy}
                  className="mt-3 rounded-full border border-dashed border-line px-3 py-1.5 text-[12px] text-muted transition-colors hover:bg-soft disabled:opacity-50"
                >
                  {copy.orderCta}
                </button>
              )}
            </div>
          </div>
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
                <p className="mb-0.5 text-[10px] font-semibold text-accent">{copy.staffLabel}</p>
              ) : null}
              {m.from === "ai" ? (
                <p className="mb-0.5 text-[10px] font-semibold text-accent">{copy.assistantLabel}</p>
              ) : null}
              {m.from === "ai" ? <MessageText text={m.text} /> : m.text}
            </div>
          </div>
        ))}
        {followUps.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {followUps.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => void send(chip)}
                disabled={!token || busy}
                className="rounded-full border border-line bg-bg px-3 py-1.5 text-[12px] text-ink transition-colors hover:bg-soft disabled:opacity-50"
              >
                {chip}
              </button>
            ))}
          </div>
        ) : null}
        {awaitingReply ? (
          <div className="flex justify-end" aria-live="polite">
            <div className="rounded-xl bg-ai-bg px-3 py-2 text-sm">
              <p className="mb-1 text-[10px] font-semibold text-accent">{copy.assistantLabel}</p>
              <span className="inline-flex items-center gap-1 text-muted">
                <span className="size-1.5 animate-bounce rounded-full bg-muted" />
                <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:120ms]" />
                <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:240ms]" />
                <span className="ms-1 text-[11px]">{copy.typing}</span>
              </span>
            </div>
          </div>
        ) : null}
        {pendingText ? (
          <div className="flex justify-start">
            <div className="max-w-[85%] rounded-xl border border-dashed border-line bg-bg px-3 py-2 text-sm opacity-70">
              {pendingText}
              <span className="mt-1 block text-[10px] text-muted">
                {copy.sending}
              </span>
            </div>
          </div>
        ) : null}
        {failedText ? (
          <div className="flex justify-start">
            <div className="max-w-[85%] rounded-xl border border-bad/40 bg-bad-bg px-3 py-2 text-sm">
              {failedText}
              <button
                type="button"
                onClick={() => void send(failedText)}
                disabled={busy}
                className="mt-1 block text-[11px] font-semibold text-bad underline disabled:opacity-50"
              >
                {copy.retry}
              </button>
            </div>
          </div>
        ) : null}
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
          placeholder={copy.placeholder}
          aria-label="رسالة"
          className="min-w-0 flex-1 rounded-full border border-line bg-surface px-4 py-2.5 text-sm"
          disabled={!token}
        />
        <button
          type="submit"
          disabled={busy || !draft.trim() || !token}
          className="rounded-full bg-accent px-4 py-2.5 text-sm text-accent-ink disabled:opacity-50"
        >
          {copy.send}
        </button>
      </form>
    </main>
  );
}
