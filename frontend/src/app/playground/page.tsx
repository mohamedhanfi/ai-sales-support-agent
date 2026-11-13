import type { Metadata } from "next";

import { Playground } from "@/components/Playground";

export const metadata: Metadata = {
  title: "ساحة تجربة الـ AI",
  robots: { index: false, follow: false },
};

export default function PlaygroundPage() {
  return <Playground />;
}
