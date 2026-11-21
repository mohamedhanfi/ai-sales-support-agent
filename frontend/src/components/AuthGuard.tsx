"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { me, type AuthUser } from "@/lib/api";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [status, setStatus] = useState<"checking" | "ok" | "fail">("checking");
  const [user, setUser] = useState<AuthUser | null>(null);

  useEffect(() => {
    let active = true;
    me()
      .then((u) => {
        if (!active) return;
        if (!u) {
          setStatus("fail");
          router.replace("/login");
        } else {
          setUser(u);
          setStatus("ok");
        }
      })
      .catch(() => {
        if (!active) return;
        setStatus("fail");
        router.replace("/login");
      });
    return () => {
      active = false;
    };
  }, [router]);

  if (status !== "ok") {
    return (
      <div className="flex min-h-dvh items-center justify-center text-sm text-muted">
        جارٍ التحقق...
      </div>
    );
  }

  return <>{children}</>;
}