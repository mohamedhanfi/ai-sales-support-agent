"use client";

import Link from "next/link";
import { useEffect } from "react";

import type { HandoffAlert } from "@/lib/attention-context";

export function HandoffToast({
  alert,
  onClose,
}: {
  alert: HandoffAlert;
  onClose: () => void;
}) {
  useEffect(() => {
    const timer = setTimeout(onClose, 8000);
    return () => clearTimeout(timer);
  }, [alert.at, onClose]);

  return (
    <div
      role="alert"
      className="fixed bottom-20 start-4 z-50 w-[calc(100%-2rem)] max-w-sm rounded-xl border border-line bg-surface p-4 shadow-lg lg:bottom-6"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-bad">محادثة تحتاج تدخل</p>
          <p className="mt-1 truncate text-sm text-ink">{alert.customerName}</p>
          {alert.preview && (
            <p className="mt-0.5 truncate text-[13px] text-muted">
              {alert.preview}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="إغلاق التنبيه"
          className="rounded-md px-1.5 text-lg leading-none text-muted hover:bg-bg"
        >
          ×
        </button>
      </div>
      <Link
        href={`/inbox?conversation=${alert.id}`}
        onClick={onClose}
        className="mt-3 inline-block rounded-lg bg-accent px-3 py-1.5 text-[13px] font-medium text-white"
      >
        فتح المحادثات
      </Link>
    </div>
  );
}