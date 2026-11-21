"use client";

import { createContext, useContext, useState, type ReactNode } from "react";

const Ctx = createContext<{ count: number; setCount: (n: number) => void }>({
  count: 0,
  setCount: () => {},
});

export function AttentionProvider({ children }: { children: ReactNode }) {
  const [count, setCount] = useState(0);
  return (
    <Ctx.Provider value={{ count, setCount }}>{children}</Ctx.Provider>
  );
}

export function useAttention() {
  return useContext(Ctx);
}