import { describe, expect, it } from "vitest";

import { formatRelative } from "@/lib/time";

const NOW = new Date("2026-12-13T12:00:00");

function ago(seconds: number): string {
  return new Date(NOW.getTime() - seconds * 1000).toISOString();
}

describe("formatRelative", () => {
  it("labels fresh timestamps as now", () => {
    expect(formatRelative(ago(10), NOW)).toBe("الآن");
  });

  it("uses Arabic counted forms for minutes and hours", () => {
    expect(formatRelative(ago(60), NOW)).toBe("منذ دقيقة");
    expect(formatRelative(ago(120), NOW)).toBe("منذ دقيقتين");
    expect(formatRelative(ago(5 * 60), NOW)).toBe("منذ 5 دقائق");
    expect(formatRelative(ago(2 * 3600), NOW)).toBe("منذ ساعتين");
    expect(formatRelative(ago(3 * 3600), NOW)).toBe("منذ 3 ساعات");
  });

  it("uses days, then falls back to a formatted date", () => {
    expect(formatRelative(ago(26 * 3600), NOW)).toBe("منذ يوم");
    expect(formatRelative(ago(4 * 86400), NOW)).toBe("منذ 4 أيام");
    expect(formatRelative(ago(60 * 86400), NOW)).not.toContain("منذ");
  });

  it("returns invalid input unchanged", () => {
    expect(formatRelative("not-a-date", NOW)).toBe("not-a-date");
  });
});
