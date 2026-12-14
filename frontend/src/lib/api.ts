const API_URL =
  process.env.NEXT_PUBLIC_API_URL ??
  (typeof window !== "undefined"
    ? `http://${window.location.hostname}:8000`
    : "http://localhost:8000");

export type Health = { status: string };

export type DevSender = "customer" | "ai";

export type DevMessage = {
  sender: DevSender;
  text: string;
};

export type ToolCall = {
  tool: string;
  arguments: Record<string, unknown>;
  source: Record<string, unknown>;
};

export type FunnelStage =
  | "discover"
  | "category"
  | "brand"
  | "budget"
  | "product"
  | "details";

export type FunnelState = {
  stage: FunnelStage;
  category_key: string | null;
  subtype: string | null;
  brand_key: string | null;
  product_id: number | null;
  variant_id: number | null;
  goal: string | null;
  budget_max: number | null;
  brand_offset: number;
  product_offset: number;
  last_options: Record<string, unknown>[];
};

export type DevReply = {
  action: "reply" | "handoff";
  text: string;
  language: "ar" | "en";
  handoff_reason: string | null;
  blocked_reason: string | null;
  error_kind: string | null;
  tool_calls: ToolCall[];
  model: string | null;
  latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  stage: FunnelStage;
  llm_called: boolean;
  fallback_used: boolean;
  primary_error: string | null;
  funnel_state: FunnelState;
};

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    cache: "no-store",
    credentials: "include",
  });

  if (!response.ok) {
    throw new Error(`Request to ${path} failed with status ${response.status}`);
  }

  return (await response.json()) as T;
}

export function health(): Promise<Health> {
  return getJson<Health>("/api/health");
}

export async function devReply(
  messages: DevMessage[],
  funnelState: FunnelState | null = null,
): Promise<DevReply> {
  const response = await fetch(`${API_URL}/api/dev/reply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ messages, funnel_state: funnelState }),
  });

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (body.detail) {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      // Keep the generic message when the body is not JSON.
    }
    throw new Error(detail);
  }

  return (await response.json()) as DevReply;
}

// ── Auth (Phase 4) ────────────────────────────────────────────────────
export type AuthUser = {
  id: number;
  name: string;
  email: string;
  role: string;
};

export async function login(email: string, password: string): Promise<AuthUser> {
  const response = await fetch(`${API_URL}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) {
    throw new Error("بيانات الدخول غير صحيحة");
  }
  return (await response.json()) as AuthUser;
}

export async function logout(): Promise<void> {
  await fetch(`${API_URL}/api/auth/logout`, {
    method: "POST",
    credentials: "include",
  });
}

export async function me(): Promise<AuthUser | null> {
  const response = await fetch(`${API_URL}/api/auth/me`, {
    cache: "no-store",
    credentials: "include",
  });
  if (response.status === 401 || response.status === 403) return null;
  if (!response.ok) throw new Error("auth check failed");
  return (await response.json()) as AuthUser;
}

// ── Conversations (Phase 4) ───────────────────────────────────────────
export type BackendAiRun = {
  tool_calls?: unknown;
};

export type BackendConversation = {
  id: number;
  customer_id?: number;
  channel: string;
  status: string;
  priority: string | null;
  assigned_user_id: number | null;
  snoozed_until?: string | null;
  tags?: string[];
  customer_name: string | null;
  last_message_preview: string | null;
  handoff_reason: string | null;
  started_at: string;
  updated_at: string;
  last_customer_message_at: string | null;
  message_count: number;
  customer_conversation_count?: number;
  ai_runs?: BackendAiRun[];
  can_reply_free_form?: boolean;
  window_expires_at?: string | null;
};

export type BackendMessage = {
  id: number;
  conversation_id: number;
  sender_type: string;
  message_type: string;
  content: string | null;
  message_status: string;
  delivery_error: string | null;
  is_internal?: boolean;
  feedback_rating?: string | null;
  created_at: string;
};

export async function listConversations(
  status?: string,
): Promise<BackendConversation[]> {
  const qs = status && status !== "all" ? `?status=${status}` : "";
  return getJson<BackendConversation[]>(`/api/conversations${qs}`);
}

export async function getConversation(id: number): Promise<BackendConversation> {
  return getJson<BackendConversation>(`/api/conversations/${id}`);
}

export async function getMessages(id: number): Promise<BackendMessage[]> {
  return getJson<BackendMessage[]>(`/api/conversations/${id}/messages`);
}

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(`request failed ${response.status}`);
  return response.status === 204 ? (null as T) : ((await response.json()) as T);
}

export function assignConversation(
  id: number,
  userId?: number,
): Promise<{ status: string }> {
  return postJson<{ status: string }>(`/api/conversations/${id}/assign`, { user_id: userId ?? 0 });
}

export function returnToAi(id: number): Promise<{ status: string }> {
  return postJson<{ status: string }>(`/api/conversations/${id}/return-to-ai`, {});
}

export function resolveConversation(id: number): Promise<{ status: string }> {
  return postJson<{ status: string }>(`/api/conversations/${id}/resolve`, {});
}

export function sendHumanReply(id: number, text: string): Promise<BackendMessage> {
  return postJson<BackendMessage>(`/api/conversations/${id}/messages`, {
    conversation_id: id,
    sender_type: "human",
    message_type: "text",
    content: text,
  });
}

export type StaffUser = { id: number; name: string; email: string; role: string };

export function listUsers(): Promise<StaffUser[]> {
  return getJson<StaffUser[]>("/api/auth/users");
}

export function createInternalNote(
  id: number,
  text: string,
): Promise<BackendMessage> {
  return postJson<BackendMessage>(`/api/conversations/${id}/internal-notes`, {
    content: text,
  });
}

export function snoozeConversation(
  id: number,
  snoozedUntil: string | null,
): Promise<{ status: string; snoozed_until: string | null }> {
  return postJson(`/api/conversations/${id}/snooze`, {
    snoozed_until: snoozedUntil,
  });
}

export function setConversationTags(
  id: number,
  tags: string[],
): Promise<{ tags: string[] }> {
  return postJson(`/api/conversations/${id}/tags`, { tags });
}

export function getCustomerConversations(
  customerId: number,
): Promise<BackendConversation[]> {
  return getJson<BackendConversation[]>(
    `/api/conversations/customers/${customerId}/conversations`,
  );
}

export function sendAiFeedback(
  conversationId: number,
  messageId: number,
  rating: "up" | "down",
): Promise<{ message_id: number; rating: string }> {
  return postJson(
    `/api/conversations/${conversationId}/messages/${messageId}/feedback`,
    { rating },
  );
}

export type AnalyticsSummary = {
  range_days: number;
  conversations_total: number;
  by_status: Record<string, number>;
  needs_attention_now: number;
  urgent_waiting: number;
  resolved_in_range: number;
  handoffs_by_reason: { reason: string; count: number }[];
  messages_by_sender: Record<string, number>;
  ai_runs_total: number;
  blocked_total: number;
  blocked_previous_total: number;
  feedback_up: number;
  feedback_down: number;
  avg_ai_latency_ms: number | null;
};

export type BlockedReply = {
  id: number;
  conversation_id: number;
  customer_name: string | null;
  status: string;
  blocked_reason: string | null;
  stage: string | null;
  trigger_preview: string | null;
  review_status: string;
  created_at: string;
};

export type KnowledgeGap = {
  reason: string;
  count: number;
  examples: string[];
};

export function getAnalyticsSummary(rangeDays: number): Promise<AnalyticsSummary> {
  return getJson<AnalyticsSummary>(`/api/analytics/summary?range_days=${rangeDays}`);
}

export function listBlockedReplies(
  rangeDays: number,
  limit = 30,
): Promise<BlockedReply[]> {
  return getJson<BlockedReply[]>(
    `/api/analytics/blocked-replies?range_days=${rangeDays}&limit=${limit}`,
  );
}

export function listKnowledgeGaps(rangeDays: number): Promise<KnowledgeGap[]> {
  return getJson<KnowledgeGap[]>(`/api/analytics/knowledge-gaps?range_days=${rangeDays}`);
}

export function reviewBlockedReply(
  runId: number,
  status: "pending" | "reviewed" | "action_needed",
): Promise<{ id: number; review_status: string }> {
  return postJson(`/api/analytics/blocked-replies/${runId}/review`, { status });
}

export type ChatSession = { session_token: string; conversation_id: number };
export type ChatMessage = {
  id: number;
  sender_type: string;
  content: string;
  created_at: string;
  /** Set only when the server started a new conversation (token expired). */
  session_token?: string | null;
};
export type ChatPoll = {
  status: string;
  /** Resolved past the reopen window: rotate to a new conversation now. */
  expired: boolean;
  messages: ChatMessage[];
};

/** Chat errors carry the HTTP status so the widget can renew an expired token. */
export class ChatApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ChatApiError";
    this.status = status;
  }
}

async function chatFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, cache: "no-store" });
  if (!response.ok) {
    let detail = `request failed ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Keep the generic status message when the body is not JSON.
    }
    throw new ChatApiError(response.status, detail);
  }
  if (response.status === 204) return null as T;
  return (await response.json()) as T;
}

export async function createChatSession(displayName?: string): Promise<ChatSession> {
  return chatFetch<ChatSession>("/api/chat/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_name: displayName ?? null }),
  });
}

export async function sendChatMessage(token: string, content: string): Promise<ChatMessage> {
  return chatFetch<ChatMessage>("/api/chat/messages", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Chat-Token": token },
    body: JSON.stringify({ content }),
  });
}

export async function pollChatMessages(token: string, since = 0): Promise<ChatPoll> {
  return chatFetch<ChatPoll>(`/api/chat/messages?since=${since}`, {
    headers: { "X-Chat-Token": token },
  });
}
