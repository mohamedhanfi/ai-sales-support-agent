"use client";

import { useEffect, useState } from "react";

import { PriorityBadge, StatusBadge } from "@/components/badges";
import { SearchIcon } from "@/components/icons";
import {
  CHANNEL_LABEL,
  STATUS_FILTERS,
  type Channel,
  type Conversation,
  type ConversationStatus,
} from "@/lib/types";
import { formatDateTime, formatRelative } from "@/lib/time";

const CHANNEL_FILTERS: { value: Channel | "all"; label: string }[] = [
  { value: "all", label: "كل القنوات" },
  { value: "website", label: "الموقع" },
  { value: "telegram", label: "تليجرام" },
  { value: "whatsapp", label: "واتساب" },
];

interface ConversationListProps {
  conversations: Conversation[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  query: string;
  onQueryChange: (value: string) => void;
  filter: ConversationStatus | "all";
  onFilterChange: (value: ConversationStatus | "all") => void;
  channelFilter: Channel | "all";
  onChannelFilterChange: (value: Channel | "all") => void;
  tagFilter: string;
  onTagFilterChange: (value: string) => void;
  allTags: string[];
  urgentOnly: boolean;
  onUrgentOnlyChange: (value: boolean) => void;
  loading: boolean;
  attentionCount: number;
  apiStatus: "checking" | "online" | "offline";
  lastUpdated: Date | null;
  onRefresh: () => void;
}

export function ConversationList({
  conversations,
  selectedId,
  onSelect,
  query,
  onQueryChange,
  filter,
  onFilterChange,
  channelFilter,
  onChannelFilterChange,
  tagFilter,
  onTagFilterChange,
  allTags,
  urgentOnly,
  onUrgentOnlyChange,
  loading,
  attentionCount,
  apiStatus,
  lastUpdated,
  onRefresh,
}: ConversationListProps) {
  const [nowMs, setNowMs] = useState(0);

  useEffect(() => {
    // Initial clock sync for snooze labels is intentional.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setNowMs(Date.now());
    const timer = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);

  return (
    <section className="flex min-h-0 flex-1 flex-col border-e border-line bg-surface">
      <div className="border-b border-line px-3.5 pb-2.5 pt-3.5">
        <div className="relative">
          <SearchIcon className="pointer-events-none absolute inset-y-0 start-2.5 my-auto size-4 text-muted" />
          <input
            type="search"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder="دوّر في المحادثات"
            aria-label="البحث في المحادثات"
            className="w-full rounded-lg border border-line bg-bg py-2 pe-3 ps-8 text-sm placeholder:text-muted"
          />
        </div>

        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {STATUS_FILTERS.map(({ value, label }) => {
            const active = filter === value;
            return (
              <button
                key={value}
                type="button"
                onClick={() => onFilterChange(value)}
                aria-pressed={active}
                className={`rounded-full border px-2.5 py-0.5 text-[12px] transition-colors ${
                  active
                    ? "border-ink bg-ink text-bg"
                    : "border-line text-muted hover:bg-bg"
                }`}
              >
                {label}
              </button>
            );
          })}
        </div>

        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {CHANNEL_FILTERS.map(({ value, label }) => {
            const active = channelFilter === value;
            return (
              <button
                key={value}
                type="button"
                onClick={() => onChannelFilterChange(value)}
                aria-pressed={active}
                className={`rounded-full border px-2.5 py-0.5 text-[12px] transition-colors ${
                  active
                    ? "border-ink bg-ink text-bg"
                    : "border-line text-muted hover:bg-bg"
                }`}
              >
                {label}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => onUrgentOnlyChange(!urgentOnly)}
            aria-pressed={urgentOnly}
            className={`rounded-full border px-2.5 py-0.5 text-[12px] transition-colors ${
              urgentOnly
                ? "border-bad bg-bad text-white"
                : "border-line text-bad hover:bg-bad-bg"
            }`}
          >
            عاجل فقط
          </button>
          {allTags.length > 0 ? (
            <select
              value={tagFilter}
              onChange={(event) => onTagFilterChange(event.target.value)}
              aria-label="فلترة حسب الوسم"
              className="rounded-full border border-line bg-surface px-2 py-0.5 text-[12px] text-muted"
            >
              <option value="all">كل الوسوم</option>
              {allTags.map((tag) => (
                <option key={tag} value={tag}>
                  {tag}
                </option>
              ))}
            </select>
          ) : null}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto pb-16 lg:pb-0">
        {loading ? (
          <ul aria-label="جارٍ تحميل المحادثات">
            {[0, 1, 2, 3, 4].map((row) => (
              <li
                key={row}
                className="border-b border-line px-3.5 py-3"
              >
                <div className="h-3 w-24 animate-pulse rounded bg-line" />
                <div className="mt-2 h-3 w-full animate-pulse rounded bg-line" />
                <div className="mt-2 h-3 w-16 animate-pulse rounded bg-line" />
              </li>
            ))}
          </ul>
        ) : conversations.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm text-muted">
            {query.trim()
              ? "لا نتائج مطابقة للبحث ده"
              : "مفيش محادثات بالفلتر ده"}
          </p>
        ) : (
          <ul>
            {conversations.map((conversation) => {
              const selected = conversation.id === selectedId;
              const lastMessage = conversation.messages
                .filter((message) => message.sender !== "system")
                .at(-1);
              const priorityBorder =
                conversation.status === "NEEDS_ATTENTION"
                  ? conversation.priority === "URGENT"
                    ? "border-s-bad"
                    : conversation.priority === "MEDIUM"
                      ? "border-s-warn"
                      : "border-s-transparent"
                  : selected
                    ? "border-s-accent"
                    : "border-s-transparent";

              return (
                <li key={conversation.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(conversation.id)}
                    aria-current={selected ? "true" : undefined}
                    className={`block w-full border-b border-s-4 border-line px-3.5 py-3 text-start transition-colors ${priorityBorder} ${
                      selected ? "bg-soft" : "hover:bg-bg"
                    }`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold">
                        {conversation.customerName}
                      </span>
                      <span
                        className={`shrink-0 text-[11px] ${
                          conversation.status === "NEEDS_ATTENTION" &&
                          conversation.priority === "URGENT"
                            ? "font-semibold text-bad"
                            : "text-muted"
                        }`}
                        title={formatDateTime(conversation.updatedAt)}
                      >
                        {conversation.status === "NEEDS_ATTENTION"
                          ? `بانتظار الرد ${formatRelative(conversation.updatedAt)}`
                          : formatRelative(conversation.updatedAt)}
                      </span>
                    </span>
                    <span className="mt-0.5 block truncate text-[13px] text-muted">
                      {lastMessage?.text ?? conversation.lastMessagePreview ?? "لا توجد رسائل"}
                    </span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-1">
                      <StatusBadge status={conversation.status} />
                      <span className="text-[11px] text-muted">
                        {CHANNEL_LABEL[conversation.channel]}
                      </span>
                      {conversation.status === "NEEDS_ATTENTION" && (
                        <PriorityBadge priority={conversation.priority} />
                      )}
                      {conversation.snoozedUntil &&
                      new Date(conversation.snoozedUntil).getTime() >
                        nowMs ? (
                        <span
                          className="rounded-full bg-soft px-2 py-0.5 text-[10px] text-muted"
                          title={formatDateTime(conversation.snoozedUntil)}
                        >
                          مؤجل حتى {formatRelative(conversation.snoozedUntil)}
                        </span>
                      ) : null}
                      {(conversation.tags ?? []).slice(0, 2).map((tag) => (
                        <span
                          key={tag}
                          className="rounded-full border border-line px-2 py-0.5 text-[10px] text-muted"
                        >
                          {tag}
                        </span>
                      ))}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-line px-3.5 py-2 text-[11px] text-muted">
        <span>{attentionCount} محادثة تحتاج تدخل</span>
        <span className="flex items-center gap-1.5">
          {lastUpdated ? (
            <span title={lastUpdated.toLocaleString()}>
              {lastUpdated.toLocaleTimeString()}
            </span>
          ) : null}
          <button
            type="button"
            onClick={onRefresh}
            className="rounded border border-line px-1.5 py-0.5 text-[10px] hover:bg-bg"
            aria-label="تحديث"
          >
            ↻
          </button>
          <span
            aria-hidden="true"
            className={`size-2 rounded-full ${
              apiStatus === "online"
                ? "bg-accent"
                : apiStatus === "offline"
                  ? "bg-bad"
                  : "bg-muted"
            }`}
          />
          {apiStatus === "online"
            ? "متصل بالـ API"
            : apiStatus === "offline"
              ? "غير متصل"
              : "جارٍ التحقق"}
        </span>
      </div>
    </section>
  );
}
