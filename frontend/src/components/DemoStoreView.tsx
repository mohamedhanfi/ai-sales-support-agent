"use client";

import Link from "next/link";
import { useState } from "react";

import { ChatIcon } from "@/components/icons";
import { demoStore, initialProducts } from "@/lib/demo-data";

export function DemoStoreView() {
  const [chatOpen, setChatOpen] = useState(false);
  const featured = initialProducts.slice(0, 4);

  return (
    <div className="min-h-dvh bg-bg">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-5xl items-center gap-3 px-4 py-3">
          <span className="text-base font-semibold">{demoStore.name}</span>
          <nav className="ms-3 hidden gap-4 text-[13px] text-muted sm:flex">
            <span>الرئيسية</span>
            <span>المنتجات</span>
            <span>العروض</span>
          </nav>
          <span className="ms-auto rounded-full bg-warn-bg px-2.5 py-0.5 text-[11px] text-warn">
            نسخة تجريبية
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 pb-24 pt-8">
        <section className="rounded-2xl border border-line bg-surface p-6 sm:p-8">
          <p className="text-[12px] text-muted">واجهة متجر وهمية</p>
          <h1 className="mt-1 text-2xl font-semibold sm:text-3xl">
            متجر تجريبي لعرض المحادثة
          </h1>
          <p className="mt-2 max-w-xl text-sm text-muted">
            صفحة متجر بسيطة تستضيف واجهة المحادثة داخل إطار، لتجربة تجربة العميل
            من الموقع. لا توجد عمليات شراء أو أسعار حقيقية.
          </p>
          <button
            type="button"
            onClick={() => setChatOpen(true)}
            className="mt-4 inline-flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-ink hover:opacity-90"
          >
            <ChatIcon className="size-4" />
            افتح المحادثة
          </button>
        </section>

        <h2 className="mt-8 text-lg font-semibold">منتجات للعرض</h2>
        <div className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
          {featured.map((product) => (
            <article
              key={product.id}
              className="overflow-hidden rounded-xl border border-line bg-surface"
            >
              <div className="grid h-28 place-items-center bg-soft text-2xl font-semibold text-accent">
                {product.name.slice(0, 1)}
              </div>
              <div className="p-3">
                <p className="text-sm font-medium">{product.name}</p>
                <p className="text-[12px] text-muted">
                  {product.brand ?? "غير متاح"}
                </p>
                <p className="mt-1 text-[13px]">
                  {product.price === null
                    ? "السعر غير متاح"
                    : `${product.price.toLocaleString("en")} جنيه`}
                </p>
              </div>
            </article>
          ))}
        </div>

        <p className="mt-6 text-[11px] text-muted">
          أسماء المنتجات والأسعار هنا توضيحية للعرض فقط.
        </p>
      </main>

      {chatOpen && (
        <section
          aria-label="المحادثة التجريبية"
          className="fixed bottom-20 end-4 flex h-[560px] max-h-[calc(100dvh-6rem)] w-[360px] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-xl"
        >
          <header className="flex items-center gap-2 border-b border-line px-3 py-2">
            <p className="text-[13px] font-semibold">المحادثة</p>
            <Link
              href="/widget"
              target="_blank"
              className="ms-auto text-[11px] text-accent hover:underline"
            >
              فتح في صفحة كاملة
            </Link>
            <button
              type="button"
              onClick={() => setChatOpen(false)}
              className="rounded-md px-1.5 text-muted hover:bg-bg"
              aria-label="إغلاق المحادثة"
            >
              ✕
            </button>
          </header>
          <iframe
            src="/widget"
            title="محادثة المتجر التجريبي"
            className="min-h-0 flex-1 border-0"
          />
        </section>
      )}

      <button
        type="button"
        onClick={() => setChatOpen((current) => !current)}
        className="fixed bottom-4 end-4 z-10 grid size-14 place-items-center rounded-full bg-accent text-accent-ink shadow-lg transition-transform hover:scale-105"
        aria-label={chatOpen ? "إغلاق المحادثة" : "فتح المحادثة"}
        aria-expanded={chatOpen}
      >
        <ChatIcon className="size-6" />
      </button>
    </div>
  );
}
