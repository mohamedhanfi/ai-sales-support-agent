import {
  PRIORITY_LABEL,
  STATUS_LABEL,
  type ConversationStatus,
  type Priority,
} from "@/lib/types";

const statusTone: Record<ConversationStatus, string> = {
  AI_HANDLING: "bg-ai-bg text-ai",
  NEEDS_ATTENTION: "bg-bad-bg text-bad",
  HUMAN_HANDLING: "bg-soft text-accent",
  RESOLVED: "bg-bg text-muted border border-line",
};

const priorityTone: Record<Priority, string> = {
  URGENT: "bg-bad-bg text-bad",
  MEDIUM: "bg-warn-bg text-warn",
  NORMAL: "bg-bg text-muted border border-line",
};

const base =
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap";

export function StatusBadge({ status }: { status: ConversationStatus }) {
  return (
    <span className={`${base} ${statusTone[status]}`}>{STATUS_LABEL[status]}</span>
  );
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span className={`${base} ${priorityTone[priority]}`}>
      {PRIORITY_LABEL[priority]}
    </span>
  );
}
