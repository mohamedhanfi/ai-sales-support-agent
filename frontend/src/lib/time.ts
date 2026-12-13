/** Arabic date/time formatting for the staff inbox. */

function counted(value: number, one: string, two: string, few: string): string {
  if (value === 1) return `منذ ${one}`;
  if (value === 2) return `منذ ${two}`;
  if (value <= 10) return `منذ ${value} ${few}`;
  return `منذ ${value} ${one}`;
}

/** "الآن" / "منذ ٥ دقائق" style label; falls back to the date after a month. */
export function formatRelative(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const seconds = Math.max(0, Math.floor((now.getTime() - date.getTime()) / 1000));
  if (seconds < 45) return "الآن";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return counted(minutes, "دقيقة", "دقيقتين", "دقائق");
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return counted(hours, "ساعة", "ساعتين", "ساعات");
  const days = Math.floor(hours / 24);
  if (days < 30) return counted(days, "يوم", "يومين", "أيام");
  return formatDateTime(iso);
}

export function formatClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    return date.toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    return date.toLocaleString("ar-EG", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}
