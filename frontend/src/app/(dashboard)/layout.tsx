import { DashboardShell } from "@/components/DashboardShell";
import { DemoDataProvider } from "@/lib/demo-context";

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <DemoDataProvider>
      <DashboardShell>{children}</DashboardShell>
    </DemoDataProvider>
  );
}
