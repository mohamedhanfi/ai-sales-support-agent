import { networkInterfaces } from "node:os";
import type { NextConfig } from "next";

// Allow HMR/dev resources when the app is opened from a LAN IP.
const devOrigins = new Set<string>(["localhost", "127.0.0.1"]);
for (const nets of Object.values(networkInterfaces())) {
  for (const net of nets ?? []) {
    if (net.family === "IPv4" && !net.internal) devOrigins.add(net.address);
  }
}

// Only the store pages listed here may embed `/widget` (SID 7.2). The widget
// is same-origin with `/demo-store` in the demo, so `'self'` is always allowed;
// extra origins come from a comma- or space-separated WIDGET_ALLOWED_ORIGINS.
function widgetFrameAncestors(): string {
  const configured = (process.env.WIDGET_ALLOWED_ORIGINS ?? "")
    .split(/[\s,]+/)
    .map((origin) => origin.trim())
    .filter(Boolean);
  return ["'self'", ...configured].join(" ");
}

const nextConfig: NextConfig = {
  async headers() {
    return [
      // Every other route, including the dashboard, must not be frameable.
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
      // The widget may be framed only by the configured store origins.
      {
        source: "/widget",
        headers: [
          {
            key: "Content-Security-Policy",
            value: `frame-ancestors ${widgetFrameAncestors()}`,
          },
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
        ],
      },
    ];
  },
  async redirects() {
    return [{ source: "/", destination: "/inbox", permanent: false }];
  },
  allowedDevOrigins: [...devOrigins],
  // Hide the Next.js dev-tools indicator (the "N" button) permanently;
  // compile/runtime errors still surface in development.
  devIndicators: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
