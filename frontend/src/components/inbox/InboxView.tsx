"use client";

import { useEffect, useMemo, useState } from "react";

import { ConversationList } from "@/components/inbox/ConversationList";
import { ConversationPane } from "@/components/inbox/ConversationPane";
import { ContextPane } from "@/components/inbox/ContextPane";
import { health } from "@/lib/api";
import { useDemoData } from "@/lib/demo-context";
import type { ConversationStatus } from "@/lib/types";

export function InboxView() {
  const {
    conversations,
    attentionCount,
    assignConversation,
    returnToAi,
    resolveConversation,
    sendHumanReply,
  } = useDemoData();

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [filter, setFilter] = useState<ConversationStatus | "all">("all");
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">(
    "checking",
  );

  useEffect(() => {
    const timer = setTimeout(() => setLoading(false), 350);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    let active = true;

    health()
      .then((result) => {
        if (active) {
          setApiStatus(result.status === "ok" ? "online" : "offline");
        }
      })
      .catch(() => {
        if (active) {
          setApiStatus("offline");
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const visibleConversations = useMemo(() => {
    const term = query.trim().toLowerCase();

    return conversations.filter((conversation) => {
      if (filter !== "all" && conversation.status !== filter) {
        return false;
      }

      if (!term) {
        return true;
      }

      const haystack =
        conversation.customerName +
        " " +
        conversation.messages.map((message) => message.text).join(" ");

      return haystack.toLowerCase().includes(term);
    });
  }, [conversations, filter, query]);

  const selected =
    conversations.find((conversation) => conversation.id === selectedId) ?? null;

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
          loading={loading}
          attentionCount={attentionCount}
          apiStatus={apiStatus}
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
          onAssign={assignConversation}
          onReturnToAi={returnToAi}
          onResolve={resolveConversation}
          onSend={sendHumanReply}
        />
      </div>

      <div className="hidden min-h-0 lg:flex">
        <ContextPane conversation={selected} />
      </div>
    </div>
  );
}
