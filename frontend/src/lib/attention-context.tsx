"use client";

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { listConversations } from "@/lib/api";

export type HandoffAlert = {
  id: number;
  customerName: string;
  preview: string;
  at: number;
};

type AttentionValue = {
  count: number;
  setCount: (n: number) => void;
  alert: HandoffAlert | null;
  dismissAlert: () => void;
};

const Ctx = createContext<AttentionValue>({
  count: 0,
  setCount: () => {},
  alert: null,
  dismissAlert: () => {},
});

const POLL_MS = 5000;

export function AttentionProvider({ children }: { children: ReactNode }) {
  const [count, setCount] = useState(0);
  const [alert, setAlert] = useState<HandoffAlert | null>(null);
  const knownIds = useRef<Set<number> | null>(null);

  // Poll here, not only inside the inbox, so a new handoff raises an alert
  // on any dashboard page.
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const rows = await listConversations("NEEDS_ATTENTION");
        if (!active) return;
        setCount(rows.length);
        const ids = new Set(rows.map((row) => row.id));
        const known = knownIds.current;
        knownIds.current = ids;
        // First successful load seeds the baseline without alerting.
        if (known === null) return;
        const fresh = rows.filter((row) => !known.has(row.id));
        if (fresh.length > 0) {
          const row = fresh[fresh.length - 1];
          setAlert({
            id: row.id,
            customerName: row.customer_name ?? `عميل ${row.id}`,
            preview: row.last_message_preview ?? "",
            at: Date.now(),
          });
        }
      } catch {
        /* offline or logged out: keep the last state */
      }
    };
    poll();
    const timer = setInterval(poll, POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <Ctx.Provider
      value={{ count, setCount, alert, dismissAlert: () => setAlert(null) }}
    >
      {children}
    </Ctx.Provider>
  );
}

export function useAttention() {
  return useContext(Ctx);
}