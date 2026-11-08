"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

export function LoginForm() {
  const router = useRouter();

  return (
    <div className="flex min-h-dvh items-center justify-center bg-bg px-4 py-10">
      <div className="w-full max-w-sm rounded-2xl border border-line bg-surface p-6 shadow-sm">
        <div className="mb-6">
          <h1 className="text-lg font-semibold">مساعد المبيعات والدعم</h1>
          <p className="text-[13px] text-muted">لوحة المتجر التجريبي</p>
        </div>

        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            router.push("/inbox");
          }}
        >
          <label className="block text-[13px]">
            البريد الإلكتروني
            <input
              type="email"
              required
              autoComplete="username"
              placeholder="name@example.com"
              className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm"
            />
          </label>

          <label className="block text-[13px]">
            كلمة المرور
            <input
              type="password"
              required
              autoComplete="current-password"
              placeholder="••••••••"
              className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm"
            />
          </label>

          <button
            type="submit"
            className="w-full rounded-lg bg-accent py-2 text-sm font-medium text-accent-ink transition-opacity hover:opacity-90"
          >
            دخول
          </button>
        </form>

        <p className="mt-4 rounded-lg bg-warn-bg px-2.5 py-2 text-[11px] leading-relaxed text-warn">
          نسخة تجريبية: لا يوجد تحقق من بيانات الدخول، وأي قيمة تفتح لوحة العرض.
        </p>

        <div className="mt-4 flex items-center justify-between text-[12px] text-muted">
          <Link href="/demo-store" className="hover:underline">
            المتجر التجريبي
          </Link>
          <Link href="/widget" className="hover:underline">
            واجهة المحادثة
          </Link>
        </div>
      </div>
    </div>
  );
}
