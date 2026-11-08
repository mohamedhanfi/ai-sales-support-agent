import type { Metadata } from "next";

import { WidgetChat } from "@/components/WidgetChat";

export const metadata: Metadata = {
  title: "واجهة المحادثة",
  robots: { index: false, follow: false },
};

export default function WidgetPage() {
  return <WidgetChat />;
}
