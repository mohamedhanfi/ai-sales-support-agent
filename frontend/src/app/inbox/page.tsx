"use client";

import { useEffect, useState } from "react";

import { health } from "@/lib/api";

export default function InboxPage() {
  const [connected, setConnected] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;

    health()
      .then((result) => {
        if (active) {
          setConnected(result.status === "ok");
        }
      })
      .catch(() => {
        if (active) {
          setConnected(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-2 p-8">
      <h1 className="text-2xl font-semibold">صندوق الوارد</h1>
      <p className="text-zinc-600 dark:text-zinc-400">قريبًا</p>
      {connected !== null && (
        <p
          aria-live="polite"
          className={connected ? "text-emerald-600" : "text-red-600"}
        >
          {connected ? "متصل بالـ API" : "غير متصل"}
        </p>
      )}
    </main>
  );
}
