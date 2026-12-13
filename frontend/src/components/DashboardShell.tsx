"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { HandoffToast } from "@/components/HandoffToast";
import { BellIcon, BellOffIcon, BoxIcon, ChartIcon, InboxIcon } from "@/components/icons";
import { logout } from "@/lib/api";
import { playHandoffBeep } from "@/lib/alert-sound";
import { useAttention } from "@/lib/attention-context";
import { demoStore, demoUser } from "@/lib/demo-data";

const navigation = [
  { href: "/inbox", label: "المحادثات", icon: InboxIcon },
  { href: "/products", label: "المنتجات", icon: BoxIcon },
  { href: "/analytics", label: "التحليلات", icon: ChartIcon },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { count: attentionCount, alert, dismissAlert } = useAttention();
  const [loggingOut, setLoggingOut] = useState(false);
  const [alertsEnabled, setAlertsEnabled] = useState(true);
  const lastAlertAt = useRef(0);

  useEffect(() => {
    try {
      setAlertsEnabled(localStorage.getItem("handoff-alerts") !== "0");
    } catch {
      /* storage unavailable */
    }
  }, []);

  const toggleAlerts = () => {
    const next = !alertsEnabled;
    setAlertsEnabled(next);
    try {
      localStorage.setItem("handoff-alerts", next ? "1" : "0");
    } catch {
      /* storage unavailable */
    }
    // Permission must be requested from a user gesture.
    if (
      next &&
      typeof Notification !== "undefined" &&
      Notification.permission === "default"
    ) {
      void Notification.requestPermission();
    }
  };

  useEffect(() => {
    if (!alert || alert.at === lastAlertAt.current) return;
    lastAlertAt.current = alert.at;
    if (!alertsEnabled) return;
    playHandoffBeep();
    if (
      document.visibilityState === "hidden" &&
      typeof Notification !== "undefined" &&
      Notification.permission === "granted"
    ) {
      const notification = new Notification("محادثة تحتاج تدخل", {
        body: alert.preview
          ? `${alert.customerName}: ${alert.preview}`
          : alert.customerName,
      });
      notification.onclick = () => {
        window.focus();
        notification.close();
      };
    }
  }, [alert, alertsEnabled]);

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
    } catch {
      // ignore; still redirect
    } finally {
      setLoggingOut(false);
      window.location.href = "/login";
    }
  };

  const isActive = (href: string) =>
    pathname === href || pathname.startsWith(`${href}/`);

  const pageLabel = pathname.startsWith("/products")
    ? "المنتجات"
    : pathname.startsWith("/analytics")
      ? "التحليلات"
      : "صندوق الوارد";

  useEffect(() => {
    document.title =
      attentionCount > 0
        ? `(${attentionCount}) ${pageLabel} | مساعد المبيعات`
        : `${pageLabel} | مساعد المبيعات`;
  }, [attentionCount, pageLabel]);

  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh lg:flex-row lg:overflow-hidden">
      <aside className="hidden w-52 shrink-0 flex-col border-e border-line bg-surface lg:flex">
        <div className="px-5 pb-4 pt-6">
          <p className="text-[17px] font-semibold">{demoStore.name}</p>
          <p className="text-[13px] text-muted">لوحة المتجر التجريبي</p>
        </div>

        <nav className="flex flex-col gap-0.5 px-3" aria-label="التنقل الرئيسي">
          {navigation.map(({ href, label, icon: Icon }) => {
            const active = isActive(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-sm transition-colors ${
                  active
                    ? "bg-soft font-semibold text-accent"
                    : "text-ink hover:bg-bg"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Icon className="size-4" />
                  {label}
                </span>
                {href === "/inbox" && attentionCount > 0 && (
                  <span className="min-w-5 rounded-full bg-bad px-1.5 text-center text-[11px] font-medium text-white">
                    {attentionCount}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto px-5 py-4 text-[13px] text-muted">
          <p>
            {demoUser.name}، {demoUser.role}
          </p>
          <p className="mt-2 inline-flex rounded-full bg-warn-bg px-2 py-0.5 text-[11px] text-warn">
            بيانات تجريبية
          </p>
          <button
            type="button"
            onClick={toggleAlerts}
            aria-pressed={alertsEnabled}
            className="mt-3 flex w-full items-center justify-between gap-2 rounded-lg border border-line px-2.5 py-1.5 text-[12px] text-ink transition-colors hover:bg-bg"
          >
            <span className="flex items-center gap-2">
              {alertsEnabled ? (
                <BellIcon className="size-4" />
              ) : (
                <BellOffIcon className="size-4" />
              )}
              تنبيهات التدخل
            </span>
            <span className={alertsEnabled ? "text-accent" : "text-muted"}>
              {alertsEnabled ? "مفعّلة" : "متوقفة"}
            </span>
          </button>
          <button
            type="button"
            onClick={handleLogout}
            disabled={loggingOut}
            className="mt-3 w-full rounded-lg border border-line px-2.5 py-1.5 text-[12px] text-ink transition-colors hover:bg-bg disabled:opacity-60"
          >
            {loggingOut ? "جارٍ الخروج..." : "تسجيل الخروج"}
          </button>
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-line bg-surface px-4 py-3 lg:hidden">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{demoStore.name}</p>
            <p className="text-[11px] text-muted">بيانات تجريبية</p>
          </div>
          <div className="ms-auto flex shrink-0 items-center gap-2">
            {attentionCount > 0 && (
              <span className="rounded-full bg-bad px-2 py-0.5 text-[11px] font-medium text-white">
                {attentionCount} تحتاج تدخل
              </span>
            )}
            <button
              type="button"
              onClick={toggleAlerts}
              aria-pressed={alertsEnabled}
              aria-label="تنبيهات التدخل"
              className={`rounded-lg border border-line p-1.5 transition-colors hover:bg-bg ${
                alertsEnabled ? "text-accent" : "text-muted"
              }`}
            >
              {alertsEnabled ? (
                <BellIcon className="size-4" />
              ) : (
                <BellOffIcon className="size-4" />
              )}
            </button>
          </div>
        </header>

        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {children}
        </main>

        <nav
          className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-3 border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden"
          aria-label="التنقل الرئيسي"
        >
          {navigation.map(({ href, label, icon: Icon }) => {
            const active = isActive(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`relative flex flex-col items-center gap-1 py-2 text-[11px] ${
                  active ? "font-semibold text-accent" : "text-muted"
                }`}
              >
                <Icon className="size-5" />
                {label}
                {href === "/inbox" && attentionCount > 0 && (
                  <span className="absolute end-[calc(50%-22px)] top-1.5 min-w-4 rounded-full bg-bad px-1 text-center text-[10px] font-medium text-white">
                    {attentionCount}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>
      </div>

      {alert && alertsEnabled && (
        <HandoffToast alert={alert} onClose={dismissAlert} />
      )}
    </div>
  );
}
