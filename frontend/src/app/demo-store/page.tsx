import type { Metadata } from "next";

import { DemoStoreView } from "@/components/DemoStoreView";

export const metadata: Metadata = {
  title: "المتجر التجريبي",
};

export default function DemoStorePage() {
  return <DemoStoreView />;
}
