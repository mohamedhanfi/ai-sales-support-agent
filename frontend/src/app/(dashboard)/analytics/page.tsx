import type { Metadata } from "next";

import { AnalyticsView } from "@/components/analytics/AnalyticsView";

export const metadata: Metadata = {
  title: "التحليلات",
};

// AuthGuard only renders this segment on the client, so it cannot be part of
// the static shell; opt out of instant-navigation validation (dev overlay).
export const instant = false;

export default function AnalyticsPage() {
  return <AnalyticsView />;
}
