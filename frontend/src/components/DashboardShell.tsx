"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { BoxIcon, ChartIcon, InboxIcon } from "@/components/icons";
import { logout } from "@/lib/api";
import { useAttention } from "@/lib/attention-context";
import { demoStore, demoUser } from "@/lib/demo-data";

const navigation = [
  { href: "/inbox", label: "المحادثات", icon: InboxIcon },
  { href: "/products", label: "المنتجات", icon: BoxIcon },
  { href: "/analytics", label: "التحليلات", icon: ChartIcon },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { count: attentionCount } = useAttention();
  const [loggingOut, setLoggingOut] = useState(false);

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
          {attentionCount > 0 && (
            <span className="ms-auto rounded-full bg-bad px-2 py-0.5 text-[11px] font-medium text-white">
              {attentionCount} تحتاج تدخل
            </span>
          )}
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
    </div>
  );
}
