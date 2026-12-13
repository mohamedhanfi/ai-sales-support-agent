import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import { DashboardShell } from "@/components/DashboardShell";
import { AttentionProvider } from "@/lib/attention-context";
import { playHandoffBeep } from "@/lib/alert-sound";
import { listConversations, type BackendConversation } from "@/lib/api";

const mockReplace = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/products",
  useRouter: () => ({ replace: mockReplace, push: vi.fn() }),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, listConversations: vi.fn(), logout: vi.fn() };
});

vi.mock("@/lib/alert-sound", () => ({ playHandoffBeep: vi.fn() }));

const mockedList = vi.mocked(listConversations);
const mockedBeep = vi.mocked(playHandoffBeep);

const notificationInstances: Array<{
  title: string;
  options?: { body?: string };
  close: ReturnType<typeof vi.fn>;
}> = [];

class FakeNotification {
  static permission = "default";
  static requestPermission = vi.fn(async () => "granted");
  title: string;
  options?: { body?: string };
  onclick: (() => void) | null = null;
  close = vi.fn();
  constructor(title: string, options?: { body?: string }) {
    this.title = title;
    this.options = options;
    notificationInstances.push(this);
  }
}

function row(id: number): BackendConversation {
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
  };
}

function renderShell() {
  return render(
    <AttentionProvider>
      <DashboardShell>
        <div>page content</div>
      </DashboardShell>
    </AttentionProvider>,
  );
}

function toggleButtons() {
  return screen.getAllByRole("button", { name: /تنبيهات التدخل/ });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  window.localStorage.clear();
  notificationInstances.length = 0;
  FakeNotification.permission = "default";
  vi.stubGlobal("Notification", FakeNotification);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  cleanup();
});

describe("DashboardShell handoff alerts", () => {
  it("persists the toggle and asks permission only when re-enabling", async () => {
    mockedList.mockResolvedValue([]);
    renderShell();
    await advance(0);

    fireEvent.click(toggleButtons()[0]);
    expect(window.localStorage.getItem("handoff-alerts")).toBe("0");
    expect(toggleButtons()[0]).toHaveAttribute("aria-pressed", "false");
    expect(FakeNotification.requestPermission).not.toHaveBeenCalled();

    fireEvent.click(toggleButtons()[0]);
    expect(window.localStorage.getItem("handoff-alerts")).toBe("1");
    expect(toggleButtons()[0]).toHaveAttribute("aria-pressed", "true");
    expect(FakeNotification.requestPermission).toHaveBeenCalledTimes(1);
  });

  it("loads a stored disabled preference", async () => {
    window.localStorage.setItem("handoff-alerts", "0");
    mockedList.mockResolvedValue([]);
    renderShell();
    await advance(0);

    expect(toggleButtons()[0]).toHaveAttribute("aria-pressed", "false");
  });

  it("beeps and shows a toast for a new handoff on any dashboard page", async () => {
    mockedList.mockResolvedValueOnce([]);
    renderShell();
    await advance(0);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    mockedList.mockResolvedValueOnce([row(2)]);
    await advance(5000);

    expect(mockedBeep).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert")).toHaveTextContent("عميل 2");
    expect(screen.getByText("page content")).toBeInTheDocument();
  });

  it("stays silent and toast-free when alerts are disabled", async () => {
    mockedList.mockResolvedValueOnce([]);
    renderShell();
    await advance(0);
    fireEvent.click(toggleButtons()[0]);

    mockedList.mockResolvedValueOnce([row(2)]);
    await advance(5000);

    expect(mockedBeep).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    // The badge still reflects the attention count.
    expect(screen.getAllByText(/تحتاج تدخل/).length).toBeGreaterThan(0);
  });

  it("sends a browser notification only when hidden and granted", async () => {
    FakeNotification.permission = "granted";
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    mockedList.mockResolvedValueOnce([]);
    renderShell();
    await advance(0);

    mockedList.mockResolvedValueOnce([row(3)]);
    await advance(5000);

    expect(notificationInstances).toHaveLength(1);
    expect(notificationInstances[0].title).toBe("محادثة تحتاج تدخل");
    expect(notificationInstances[0].options?.body).toContain("عميل 3");
  });

  it("skips the browser notification while the tab is visible", async () => {
    FakeNotification.permission = "granted";
    mockedList.mockResolvedValueOnce([]);
    renderShell();
    await advance(0);

    mockedList.mockResolvedValueOnce([row(3)]);
    await advance(5000);

    expect(notificationInstances).toHaveLength(0);
    expect(mockedBeep).toHaveBeenCalledTimes(1);
  });
});