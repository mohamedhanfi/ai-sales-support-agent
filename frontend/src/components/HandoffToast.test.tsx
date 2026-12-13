import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import { HandoffToast } from "@/components/HandoffToast";
import type { HandoffAlert } from "@/lib/attention-context";

const alert: HandoffAlert = {
  id: 7,
  customerName: "عميل 7",
  preview: "عايز ألغي الأوردر",
  at: 1000,
};

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

describe("HandoffToast", () => {
  it("shows the customer and preview with a link to the inbox", () => {
    render(<HandoffToast alert={alert} onClose={() => {}} />);

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("محادثة تحتاج تدخل")).toBeInTheDocument();
    expect(screen.getByText("عميل 7")).toBeInTheDocument();
    expect(screen.getByText("عايز ألغي الأوردر")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "فتح المحادثات" })).toHaveAttribute(
      "href",
      "/inbox?conversation=7",
    );
  });

  it("closes via the close button", () => {
    const onClose = vi.fn();
    render(<HandoffToast alert={alert} onClose={onClose} />);

    fireEvent.click(screen.getByRole("button", { name: "إغلاق التنبيه" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("auto-dismisses after 8 seconds", async () => {
    const onClose = vi.fn();
    render(<HandoffToast alert={alert} onClose={onClose} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(7999);
    });
    expect(onClose).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("restarts the dismiss timer for a newer alert", async () => {
    const onClose = vi.fn();
    const { rerender } = render(<HandoffToast alert={alert} onClose={onClose} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    rerender(<HandoffToast alert={{ ...alert, id: 8, at: 6000 }} onClose={onClose} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(onClose).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});