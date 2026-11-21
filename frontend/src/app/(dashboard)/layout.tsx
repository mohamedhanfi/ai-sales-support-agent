import { AuthGuard } from "@/components/AuthGuard";
import { DashboardShell } from "@/components/DashboardShell";
import { DemoDataProvider } from "@/lib/demo-context";
import { AttentionProvider } from "@/lib/attention-context";

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <DemoDataProvider>
      <AttentionProvider>
        <AuthGuard>
          <DashboardShell>{children}</DashboardShell>
        </AuthGuard>
      </AttentionProvider>
    </DemoDataProvider>
  );
}
