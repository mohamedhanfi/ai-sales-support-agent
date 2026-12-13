import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { WidgetChat } from "@/components/WidgetChat";
import {
  ChatApiError,
  createChatSession,
  pollChatMessages,
  sendChatMessage,
  type ChatMessage,
  type ChatPoll,
} from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    createChatSession: vi.fn(),
    sendChatMessage: vi.fn(),
    pollChatMessages: vi.fn(),
  };
});

const TOKEN = "widget-session-token-0001";
const STORAGE_KEY = "ai_sales_widget_session_token";

const mockedCreate = vi.mocked(createChatSession);
const mockedSend = vi.mocked(sendChatMessage);
const mockedPoll = vi.mocked(pollChatMessages);

function poll(overrides: Partial<ChatPoll> = {}): ChatPoll {
  return { status: "AI_HANDLING", expired: false, messages: [], ...overrides };
}

function message(id: number, content: string, sender = "customer"): ChatMessage {
  return {
    id,
    sender_type: sender,
    content,
    created_at: "2026-12-09T10:00:00Z",
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function renderReady() {
  render(<WidgetChat />);
  const input = await screen.findByLabelText("رسالة");
  await waitFor(() => expect(input).not.toBeDisabled());
  return input;
}

function submitButton() {
  return screen.getByRole("button", { name: "إرسال" });
}

// Fake timers must be advanced inside act so React flushes the state updates
// the polling promises trigger.
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function typeAndSubmit(input: HTMLElement, text: string) {
  fireEvent.change(input, { target: { value: text } });
  fireEvent.click(submitButton());
}

beforeEach(() => {
  vi.resetAllMocks();
  window.localStorage.clear();
  mockedCreate.mockResolvedValue({ session_token: TOKEN, conversation_id: 1 });
  mockedPoll.mockResolvedValue(poll());
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("sending states", () => {
  it("shows the message as sending until the server answers", async () => {
    const gate = deferred<ChatMessage>();
    mockedSend.mockReturnValue(gate.promise);
    const input = await renderReady();

    typeAndSubmit(input, "عايز واي بروتين");

    expect(await screen.findByText("جارٍ الإرسال…")).toBeTruthy();
    expect(screen.getByText("عايز واي بروتين", { exact: false })).toBeTruthy();
    expect(submitButton()).toBeDisabled();
    expect(mockedSend).toHaveBeenCalledWith(TOKEN, "عايز واي بروتين");

    gate.resolve(message(7, "عايز واي بروتين"));

    await waitFor(() => expect(screen.queryByText("جارٍ الإرسال…")).toBeNull());
    expect(screen.getByText("عايز واي بروتين")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "إعادة المحاولة" })).toBeNull();
  });

  it("clears the draft once the message is on its way", async () => {
    const gate = deferred<ChatMessage>();
    mockedSend.mockReturnValue(gate.promise);
    const input = await renderReady();

    typeAndSubmit(input, "سعر الكرياتين كام؟");

    expect(input).toHaveValue("");
    gate.resolve(message(8, "سعر الكرياتين كام؟"));
    await waitFor(() => expect(screen.queryByText("جارٍ الإرسال…")).toBeNull());
  });

  it("moves the message to failed and keeps the text when sending fails", async () => {
    mockedSend.mockRejectedValue(new Error("تعذر إرسال الرسالة"));
    const input = await renderReady();

    typeAndSubmit(input, "محتاج مساعدة");

    expect(await screen.findByRole("alert")).toHaveTextContent("تعذر إرسال الرسالة");
    expect(screen.queryByText("جارٍ الإرسال…")).toBeNull();
    expect(screen.getByText("محتاج مساعدة", { exact: false })).toBeTruthy();
    expect(screen.getByRole("button", { name: "إعادة المحاولة" })).toBeTruthy();
  });
});

describe("retry", () => {
  it("resends the same text without retyping it", async () => {
    mockedSend.mockRejectedValueOnce(new Error("الشبكة وقعت"));
    const input = await renderReady();
    typeAndSubmit(input, "فين طلبي؟");
    await screen.findByRole("button", { name: "إعادة المحاولة" });

    mockedSend.mockResolvedValue(message(9, "فين طلبي؟"));
    fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "إعادة المحاولة" })).toBeNull(),
    );
    expect(mockedSend).toHaveBeenCalledTimes(2);
    expect(mockedSend).toHaveBeenNthCalledWith(1, TOKEN, "فين طلبي؟");
    expect(mockedSend).toHaveBeenNthCalledWith(2, TOKEN, "فين طلبي؟");
  });

  it("clears the failure and the error banner after a successful retry", async () => {
    mockedSend.mockRejectedValueOnce(new Error("الشبكة وقعت"));
    const input = await renderReady();
    typeAndSubmit(input, "تمام");
    await screen.findByRole("alert");

    mockedSend.mockResolvedValue(message(10, "تمام"));
    fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));

    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getByText("تمام")).toBeTruthy();
    expect(input).toHaveValue("");
  });

  it("keeps the failed bubble when the retry fails again", async () => {
    mockedSend.mockRejectedValue(new Error("لسه واقع"));
    const input = await renderReady();
    typeAndSubmit(input, "محدش بيرد");
    await screen.findByRole("button", { name: "إعادة المحاولة" });

    fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));

    await waitFor(() => expect(mockedSend).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("button", { name: "إعادة المحاولة" })).toBeTruthy();
    expect(screen.getByText("محدش بيرد", { exact: false })).toBeTruthy();
  });
});

describe("duplicate sends", () => {
  it("ignores a second submit while the first is still in flight", async () => {
    const gate = deferred<ChatMessage>();
    mockedSend.mockReturnValue(gate.promise);
    const input = await renderReady();
    typeAndSubmit(input, "رسالة واحدة");
    await screen.findByText("جارٍ الإرسال…");

    const form = submitButton().closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(mockedSend).toHaveBeenCalledTimes(1);
    gate.resolve(message(11, "رسالة واحدة"));
    await waitFor(() => expect(screen.queryByText("جارٍ الإرسال…")).toBeNull());
  });

  it("does not send an empty or whitespace-only draft", async () => {
    const input = await renderReady();

    fireEvent.change(input, { target: { value: "   " } });
    expect(submitButton()).toBeDisabled();
    fireEvent.submit(submitButton().closest("form")!);

    expect(mockedSend).not.toHaveBeenCalled();
  });
});

describe("polling", () => {
  it("renders replies that arrive by polling and advances the cursor", async () => {
    vi.useFakeTimers();
    mockedPoll.mockResolvedValue(
      poll({ messages: [message(5, "عندنا واي بروتين", "ai")] }),
    );
    render(<WidgetChat />);
    await advance(0);

    expect(screen.getByText("عندنا واي بروتين")).toBeTruthy();
    await advance(2000);
    expect(mockedPoll).toHaveBeenLastCalledWith(TOKEN, 5);
  });

  it("shows a staff reply with the staff label", async () => {
    mockedPoll.mockResolvedValue(
      poll({
        status: "HUMAN_HANDLING",
        messages: [message(6, "أنا الموظف، هساعدك", "human")],
      }),
    );
    render(<WidgetChat />);

    expect(await screen.findByText("أنا الموظف، هساعدك")).toBeTruthy();
    expect(screen.getByText("موظف بيتابع المحادثة معاك.")).toBeTruthy();
  });

  it("shows the handoff notice while staff pick the conversation up", async () => {
    mockedPoll.mockResolvedValue(poll({ status: "NEEDS_ATTENTION" }));
    render(<WidgetChat />);

    expect(
      await screen.findByText("تم تحويل المحادثة لموظف — هيرد عليك في أقرب وقت."),
    ).toBeTruthy();
  });

  it("waits two seconds between successful polls", async () => {
    vi.useFakeTimers();
    render(<WidgetChat />);
    await advance(0);
    expect(mockedPoll).toHaveBeenCalledTimes(1);

    await advance(1999);
    expect(mockedPoll).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(mockedPoll).toHaveBeenCalledTimes(2);
  });

  it("backs off to four seconds after a transient failure", async () => {
    vi.useFakeTimers();
    mockedPoll.mockRejectedValueOnce(new Error("network down"));
    render(<WidgetChat />);
    await advance(0);
    expect(mockedPoll).toHaveBeenCalledTimes(1);

    await advance(3999);
    expect(mockedPoll).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(mockedPoll).toHaveBeenCalledTimes(2);
  });

  it("returns to the two-second interval once a poll succeeds", async () => {
    vi.useFakeTimers();
    mockedPoll.mockRejectedValueOnce(new Error("network down"));
    render(<WidgetChat />);
    await advance(0);
    await advance(4000);
    expect(mockedPoll).toHaveBeenCalledTimes(2);

    await advance(2000);
    expect(mockedPoll).toHaveBeenCalledTimes(3);
  });

  it("caps the backoff at fifteen seconds", async () => {
    vi.useFakeTimers();
    mockedPoll.mockRejectedValue(new Error("still down"));
    render(<WidgetChat />);
    await advance(0);
    await advance(4000);
    await advance(8000);
    expect(mockedPoll).toHaveBeenCalledTimes(3);

    await advance(14999);
    expect(mockedPoll).toHaveBeenCalledTimes(3);
    await advance(1);
    expect(mockedPoll).toHaveBeenCalledTimes(4);
  });

  it("starts a fresh session when the stored token is rejected", async () => {
    window.localStorage.setItem(STORAGE_KEY, "stale-token-value-0001");
    mockedPoll.mockRejectedValueOnce(new ChatApiError(401, "session not found"));
    mockedCreate.mockResolvedValue({ session_token: TOKEN, conversation_id: 2 });

    render(<WidgetChat />);

    await waitFor(() => expect(mockedCreate).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(window.localStorage.getItem(STORAGE_KEY)).toBe(TOKEN),
    );
  });
});