"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { login } from "@/lib/api";

export function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(email, password);
      router.push("/inbox");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "خطأ في الدخول");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-dvh items-center justify-center bg-bg px-4 py-10">
      <div className="w-full max-w-sm rounded-2xl border border-line bg-surface p-6 shadow-sm">
        <div className="mb-6">
          <h1 className="text-lg font-semibold">مساعد المبيعات والدعم</h1>
          <p className="text-[13px] text-muted">لوحة المتجر</p>
        </div>

        <form className="space-y-3" onSubmit={onSubmit}>
          <label className="block text-[13px]">
            البريد الإلكتروني
            <input
              type="email"
              required
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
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
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm"
            />
          </label>

          {error && (
            <p className="rounded-lg bg-warn-bg px-2.5 py-2 text-[12px] text-warn">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-accent py-2 text-sm font-medium text-accent-ink transition-opacity hover:opacity-90 disabled:opacity-60"
          >
            {loading ? "جارٍ الدخول..." : "دخول"}
          </button>
        </form>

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