"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ConversationList } from "@/components/inbox/ConversationList";
import { ConversationPane } from "@/components/inbox/ConversationPane";
import { ContextPane } from "@/components/inbox/ContextPane";
import {
  health,
  listConversations,
  listUsers,
  createInternalNote,
  getMessages,
  getConversation,
  assignConversation as apiAssign,
  snoozeConversation as apiSnooze,
  setConversationTags as apiSetTags,
  sendAiFeedback as apiFeedback,
  returnToAi as apiReturnToAi,
  resolveConversation as apiResolve,
  sendHumanReply as apiSend,
  type StaffUser,
} from "@/lib/api";
import { useAttention } from "@/lib/attention-context";
import { CHANNEL_LABEL } from "@/lib/types";
import type {
  Channel,
  Conversation,
  ConversationStatus,
  HandoffReason,
  Message,
  Priority,
} from "@/lib/types";
import type { BackendAiRun, BackendConversation, BackendMessage } from "@/lib/api";

type ToolCallLike = { tool?: unknown; source?: unknown };

function extractAiSources(aiRuns: BackendAiRun[] | undefined): string[] {
  if (!Array.isArray(aiRuns)) return [];
  const out: string[] = [];
  const seen = new Set<string>();
  // Most recent first.
  for (const run of [...aiRuns].reverse()) {
    let calls: unknown[] = [];
    try {
      const parsed: unknown =
        typeof run.tool_calls === "string"
          ? (JSON.parse(run.tool_calls) as unknown)
          : run.tool_calls;
      // New rows carry {tool_calls, fallback_used}; older rows are a bare list.
      if (Array.isArray(parsed)) {
        calls = parsed;
      } else if (
        parsed !== null &&
        typeof parsed === "object" &&
        Array.isArray((parsed as { tool_calls?: unknown }).tool_calls)
      ) {
        calls = (parsed as { tool_calls: unknown[] }).tool_calls;
      }
    } catch {
      calls = [];
    }
    for (const entry of calls) {
      if (entry === null || typeof entry !== "object") continue;
      const call = entry as ToolCallLike;
      const src = call.source;
      if (src && typeof src === "object") {
        const table = (src as { table?: unknown }).table;
        const id = (src as { id?: unknown }).id;
        const tableLabels: Record<string, string> = {
          products: "منتجات",
          product_variants: "مقاسات",
          product: "منتج",
          variant: "مقاس",
        };
        const tableLabel =
          typeof table === "string" ? (tableLabels[table] ?? "مصادر") : "";
        const label = table
          ? (Array.isArray(id)
              ? `${tableLabel} #${id.join(", ")}`
              : `${tableLabel} #${id}`)
          : (call.tool ?? "");
        if (label && !seen.has(String(label))) {
          seen.add(String(label));
          out.push(String(label));
        }
      } else if (call.tool) {
        const label = String(call.tool);
        if (!seen.has(label)) {
          seen.add(label);
          out.push(label);
        }
      }
    }
  }
  return out;
}

function toMessage(m: BackendMessage): Message {
  return {
    id: String(m.id),
    sender: m.sender_type as Message["sender"],
    text: m.content ?? "",
    at: m.created_at,
    status: m.message_status as Message["status"],
    deliveryError: m.delivery_error,
    isInternal: m.is_internal ?? false,
    feedback:
      m.feedback_rating === "up" || m.feedback_rating === "down"
        ? m.feedback_rating
        : null,
  };
}

function toConversation(
  c: BackendConversation,
  messages: BackendMessage[] = [],
): Conversation {
  return {
    id: c.id,
    customerId: c.customer_id,
    customerName: c.customer_name ?? `عميل ${c.id}`,
    channel: c.channel as Conversation["channel"],
    customerRef:
      CHANNEL_LABEL[c.channel as Conversation["channel"]] ?? "الموقع",
    status: c.status as Conversation["status"],
    priority: (c.priority ?? "NORMAL") as Priority,
    handoffReason: (c.handoff_reason ?? null) as HandoffReason | null,
    assignee: c.assigned_user_id ? String(c.assigned_user_id) : null,
    updatedAt: c.updated_at,
    snoozedUntil: c.snoozed_until ?? null,
    tags: c.tags ?? [],
    withinServiceWindow: true,
    messages: messages.map(toMessage),
    lastMessagePreview: c.last_message_preview,
  };
}

export function InboxView() {
  const { setCount } = useAttention();

  const msgStore = useRef<Map<number, BackendMessage[]>>(new Map());
  const [conversations, setConversations] = useState<Conversation[]>([]);
  // Deep link: /inbox?conversation=<id> opens that conversation (used by the
  // analytics blocked-replies list).
  const [selectedId, setSelectedId] = useState<number | null>(() => {
    if (typeof window === "undefined") return null;
    const id = Number(new URLSearchParams(window.location.search).get("conversation"));
    return Number.isInteger(id) && id > 0 ? id : null;
  });
  const [filter, setFilter] = useState<ConversationStatus | "all">("all");
  const [channelFilter, setChannelFilter] = useState<Channel | "all">("all");
  const [tagFilter, setTagFilter] = useState<string>("all");
  const [urgentOnly, setUrgentOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">(
    "checking",
  );
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [users, setUsers] = useState<StaffUser[]>([]);

  useEffect(() => {
    let active = true;
    listUsers()
      .then((rows) => {
        if (active) setUsers(rows);
      })
      .catch(() => {
        /* assignment picker stays hidden when the directory is unavailable */
      });
    return () => {
      active = false;
    };
  }, []);

  const refreshList = useCallback(async () => {
    try {
      const rows = await listConversations(filter === "all" ? undefined : filter);
      setConversations((prev) => {
        const msgMap = msgStore.current;
        const next = rows.map((r) => {
          const conv = toConversation(r, msgMap.get(r.id) ?? []);
          const prevConv = prev.find((p) => p.id === r.id);
          if (prevConv?.aiSources) conv.aiSources = prevConv.aiSources;
          return conv;
        });
        // Avoid needless re-renders that cause the UI to flicker.
        const prevSig = prev
          .map((c) => `${c.id}|${c.status}|${c.priority}|${c.handoffReason}|${c.updatedAt}|${c.messages.length}`)
          .join(";");
        const nextSig = next
          .map((c) => `${c.id}|${c.status}|${c.priority}|${c.handoffReason}|${c.updatedAt}|${c.messages.length}`)
          .join(";");
        if (prevSig === nextSig && prev.length === next.length) {
          return prev;
        }
        return next;
      });
      setApiStatus("online");
      const attention = rows.filter(
        (r) => r.status === "NEEDS_ATTENTION",
      ).length;
      setCount(attention);
      setLastUpdated(new Date());
    } catch {
      setApiStatus("offline");
    } finally {
      setLoading(false);
    }
  }, [filter, setCount]);

  useEffect(() => {
    let active = true;
    health()
      .then((r) => {
        if (active) setApiStatus(r.status === "ok" ? "online" : "offline");
      })
      .catch(() => {
        if (active) setApiStatus("offline");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    refreshList();
    const t = setInterval(refreshList, 2500);
    return () => clearInterval(t);
  }, [refreshList]);

  // Load messages for the selected conversation.
  useEffect(() => {
    if (selectedId == null) return;
    let active = true;
    const load = async () => {
      try {
        const [detail, msgs] = await Promise.all([
          getConversation(selectedId),
          getMessages(selectedId),
        ]);
        if (!active) return;
        msgStore.current.set(selectedId, msgs);
        setConversations((prev) =>
          prev.map((c) => {
            if (c.id !== selectedId) return c;
            const next = {
              ...toConversation(
                {
                  id: detail.id,
                  customer_id: c.customerId ?? detail.customer_id,
                  channel: detail.channel,
                  status: detail.status,
                  priority: detail.priority,
                  assigned_user_id: detail.assigned_user_id,
                  snoozed_until: detail.snoozed_until ?? null,
                  tags: detail.tags ?? [],
                  customer_name: c.customerName,
                  last_message_preview: c.lastMessagePreview ?? null,
                  handoff_reason: detail.handoff_reason,
                  started_at: detail.started_at,
                  updated_at: detail.updated_at,
                  last_customer_message_at: detail.last_customer_message_at,
                  message_count: msgs.length,
                },
                msgs,
              ),
              withinServiceWindow: detail.can_reply_free_form ?? true,
              customerConversations:
                detail.customer_conversation_count ?? c.customerConversations,
              aiSources: extractAiSources(detail.ai_runs),
            };
            // Skip if nothing changed to avoid re-render churn.
            if (
              c.status === next.status &&
              c.priority === next.priority &&
              c.handoffReason === next.handoffReason &&
              c.updatedAt === next.updatedAt &&
              c.messages.length === next.messages.length &&
              c.withinServiceWindow === next.withinServiceWindow
            ) {
              return c;
            }
            return next;
          }),
        );
      } catch {
        /* keep stale */
      }
    };
    load();
    const t = setInterval(load, 2500);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [selectedId]);

  const allTags = useMemo(
    () =>
      Array.from(
        new Set(conversations.flatMap((c) => c.tags ?? [])),
      ).sort(),
    [conversations],
  );

  const visibleConversations = useMemo(() => {
    const term = query.trim().toLowerCase();
    return conversations.filter((conversation) => {
      if (filter !== "all" && conversation.status !== filter) return false;
      if (channelFilter !== "all" && conversation.channel !== channelFilter) {
        return false;
      }
      if (tagFilter !== "all" && !(conversation.tags ?? []).includes(tagFilter)) {
        return false;
      }
      if (
        urgentOnly &&
        !(
          conversation.status === "NEEDS_ATTENTION" &&
          conversation.priority === "URGENT"
        )
      ) {
        return false;
      }
      if (!term) return true;
      const haystack =
        conversation.customerName +
        " " +
        conversation.messages.map((m) => m.text).join(" ") +
        " " +
        (conversation.lastMessagePreview ?? "");
      return haystack.toLowerCase().includes(term);
    });
  }, [conversations, filter, channelFilter, tagFilter, urgentOnly, query]);

  // Keyboard shortcuts: j/k or arrows move in the list, r focuses the reply.
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      const move = (delta: number) => {
        if (visibleConversations.length === 0) return;
        const index = visibleConversations.findIndex(
          (c) => c.id === selectedId,
        );
        const nextIndex =
          index < 0
            ? 0
            : Math.min(
                visibleConversations.length - 1,
                Math.max(0, index + delta),
              );
        setSelectedId(visibleConversations[nextIndex].id);
      };
      if (event.key === "ArrowDown" || event.key === "j") move(1);
      else if (event.key === "ArrowUp" || event.key === "k") move(-1);
      else if (event.key === "r") {
        document.getElementById("inbox-reply")?.focus();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [visibleConversations, selectedId]);

  const selected =
    conversations.find((c) => c.id === selectedId) ?? null;

  const onAssign = useCallback(
    async (id: number, userId?: number) => {
      try {
        await apiAssign(id, userId);
        await refreshList();
      } catch {
        /* ignore */
      }
    },
    [refreshList],
  );

  const onReturnToAi = useCallback(
    async (id: number) => {
      try {
        await apiReturnToAi(id);
        await refreshList();
      } catch {
        /* ignore */
      }
    },
    [refreshList],
  );

  const onResolve = useCallback(
    async (id: number) => {
      try {
        await apiResolve(id);
        await refreshList();
      } catch {
        /* ignore */
      }
    },
    [refreshList],
  );

  const reloadMessages = useCallback(async (id: number) => {
    const msgs = await getMessages(id);
    msgStore.current.set(id, msgs);
    setConversations((prev) =>
      prev.map((c) =>
        c.id === id ? { ...c, messages: msgs.map(toMessage) } : c,
      ),
    );
  }, []);

  const onSend = useCallback(
    async (id: number, text: string) => {
      try {
        await apiSend(id, text);
        await reloadMessages(id);
      } catch {
        /* ignore */
      }
    },
    [reloadMessages],
  );

  const onNote = useCallback(
    async (id: number, text: string) => {
      try {
        await createInternalNote(id, text);
        await reloadMessages(id);
      } catch {
        /* ignore */
      }
    },
    [reloadMessages],
  );

  const onSnooze = useCallback(
    async (id: number, snoozedUntil: string | null) => {
      try {
        await apiSnooze(id, snoozedUntil);
        await reloadMessages(id);
        await refreshList();
      } catch {
        /* ignore */
      }
    },
    [reloadMessages, refreshList],
  );

  const onTags = useCallback(
    async (id: number, tags: string[]) => {
      try {
        await apiSetTags(id, tags);
        await refreshList();
      } catch {
        /* ignore */
      }
    },
    [refreshList],
  );

  const onFeedback = useCallback(
    async (conversationId: number, messageId: number, rating: "up" | "down") => {
      try {
        await apiFeedback(conversationId, messageId, rating);
        await reloadMessages(conversationId);
      } catch {
        /* ignore */
      }
    },
    [reloadMessages],
  );

  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[340px_minmax(0,1fr)_300px]">
      <h1 className="sr-only">صندوق الوارد</h1>
      <div
        className={`min-h-0 flex-col ${
          selected ? "hidden lg:flex" : "flex"
        }`}
      >
        <ConversationList
          conversations={visibleConversations}
          selectedId={selectedId}
          onSelect={setSelectedId}
          query={query}
          onQueryChange={setQuery}
          filter={filter}
          onFilterChange={setFilter}
          channelFilter={channelFilter}
          onChannelFilterChange={setChannelFilter}
          tagFilter={tagFilter}
          onTagFilterChange={setTagFilter}
          allTags={allTags}
          urgentOnly={urgentOnly}
          onUrgentOnlyChange={setUrgentOnly}
          loading={loading}
          attentionCount={conversations.filter((c) => c.status === "NEEDS_ATTENTION").length}
          apiStatus={apiStatus}
          lastUpdated={lastUpdated}
          onRefresh={refreshList}
        />
      </div>

      <div
        className={`min-h-0 flex-col ${
          selected ? "flex" : "hidden lg:flex"
        }`}
      >
        <ConversationPane
          key={selected?.id ?? "empty"}
          conversation={selected}
          onBack={() => setSelectedId(null)}
          onAssign={onAssign}
          onReturnToAi={onReturnToAi}
          onResolve={onResolve}
          onSend={onSend}
          onNote={onNote}
          onSnooze={onSnooze}
          onFeedback={onFeedback}
        />
      </div>

      <div className="hidden min-h-0 lg:flex">
        <ContextPane
          conversation={selected}
          users={users}
          onAssign={onAssign}
          onTags={onTags}
          onSelectConversation={setSelectedId}
        />
      </div>
    </div>
  );
}