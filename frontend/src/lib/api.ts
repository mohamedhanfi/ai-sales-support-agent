const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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
  funnel_state: FunnelState;
};

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { cache: "no-store" });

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
