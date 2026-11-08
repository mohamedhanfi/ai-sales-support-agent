import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "مساعد المبيعات والدعم",
  description: "لوحة متابعة المحادثات والمنتجات والتحليلات",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ar" dir="rtl" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
