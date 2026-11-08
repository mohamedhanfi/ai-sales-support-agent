import type { Metadata } from "next";
import { IBM_Plex_Sans_Arabic } from "next/font/google";

import "./globals.css";

const plex = IBM_Plex_Sans_Arabic({
  subsets: ["arabic", "latin"],
  weight: ["400", "500", "600"],
  variable: "--font-plex-arabic",
  display: "swap",
});

export const metadata: Metadata = {
  title: {
    default: "مساعد المبيعات والدعم",
    template: "%s | مساعد المبيعات والدعم",
  },
  description: "لوحة متابعة المحادثات والمنتجات والتحليلات",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ar" dir="rtl" className={`${plex.variable} h-full`}>
      <body className="min-h-full">{children}</body>
    </html>
  );
}
