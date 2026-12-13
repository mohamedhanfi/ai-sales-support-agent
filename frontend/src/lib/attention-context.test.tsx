import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";

import {
  AttentionProvider,
  useAttention,
} from "@/lib/attention-context";
import { listConversations, type BackendConversation } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, listConversations: vi.fn() };
});

const mockedList = vi.mocked(listConversations);

function row(id: number, overrides: Partial<BackendConversation> = {}): BackendConversation {
  return {
    id,
    channel: "website",
    status: "NEEDS_ATTENTION",
    priority: "URGENT",
    assigned_user_id: null,
    customer_name: `عميل ${id}`,
    last_message_preview: "عايز ألغي الأوردر",
    handoff_reason: "needs_authority",
    started_at: "2026-12-09T10:00:00Z",
    updated_at: "2026-12-09T10:00:00Z",
    last_customer_message_at: "2026-12-09T10:00:00Z",
    message_count: 2,
    ...overrides,
  };
}

function Probe() {
  const { count, alert } = useAttention();
  return (
    <div>
      <span data-testid="count">{count}</span>
      <span data-testid="alert">{alert ? `${alert.id}|${alert.at}` : "none"}</span>
      <span data-testid="alert-name">{alert?.customerName ?? ""}</span>
    </div>
  );
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
});

afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

describe("AttentionProvider handoff detection", () => {
  it("seeds the first poll silently and updates the count", async () => {
    mockedList.mockResolvedValue([row(1)]);
    render(
      <AttentionProvider>
        <Probe />
      </AttentionProvider>,
    );
    await advance(0);

    expect(mockedList).toHaveBeenCalledWith("NEEDS_ATTENTION");
    expect(screen.getByTestId("count")).toHaveTextContent("1");
    expect(screen.getByTestId("alert")).toHaveTextContent("none");
  });

  it("raises an alert only for conversations new since the last poll", async () => {
    mockedList.mockResolvedValueOnce([row(1)]);
    render(
      <AttentionProvider>
        <Probe />
      </AttentionProvider>,
    );
    await advance(0);

    mockedList.mockResolvedValueOnce([row(1), row(2)]);
    await advance(5000);
    expect(screen.getByTestId("count")).toHaveTextContent("2");
    expect(screen.getByTestId("alert")).toHaveTextContent(/^2\|/);
    expect(screen.getByTestId("alert-name")).toHaveTextContent("عميل 2");
    const firstAlert = screen.getByTestId("alert").textContent;

    // Same rows again: no re-alert.
    mockedList.mockResolvedValueOnce([row(1), row(2)]);
    await advance(5000);
    expect(screen.getByTestId("alert")).toHaveTextContent(firstAlert!);
  });

  it("alerts again when a conversation returns to NEEDS_ATTENTION", async () => {
    mockedList.mockResolvedValueOnce([row(1)]);
    render(
      <AttentionProvider>
        <Probe />
      </AttentionProvider>,
    );
    await advance(0);

    mockedList.mockResolvedValueOnce([]);
    await advance(5000);
    expect(screen.getByTestId("alert")).toHaveTextContent("none");

    mockedList.mockResolvedValueOnce([row(1)]);
    await advance(5000);
    expect(screen.getByTestId("alert")).toHaveTextContent(/^1\|/);
  });

  it("keeps the last state when the API is unreachable", async () => {
    mockedList.mockResolvedValueOnce([row(1)]);
    render(
      <AttentionProvider>
        <Probe />
      </AttentionProvider>,
    );
    await advance(0);
    expect(screen.getByTestId("count")).toHaveTextContent("1");

    mockedList.mockRejectedValueOnce(new Error("offline"));
    await advance(5000);
    expect(screen.getByTestId("count")).toHaveTextContent("1");
    expect(screen.getByTestId("alert")).toHaveTextContent("none");
  });
});