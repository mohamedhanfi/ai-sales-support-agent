import type { Metadata } from "next";

import { InboxView } from "@/components/inbox/InboxView";

export const metadata: Metadata = {
  title: "صندوق الوارد",
};

// AuthGuard only renders this segment on the client, so it cannot be part of
// the static shell; opt out of instant-navigation validation (dev overlay).
export const instant = false;

export default function InboxPage() {
  return <InboxView />;
}
