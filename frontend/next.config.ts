import { networkInterfaces } from "node:os";
import type { NextConfig } from "next";

// Allow HMR/dev resources when the app is opened from a LAN IP.
const devOrigins = new Set<string>(["localhost", "127.0.0.1"]);
for (const nets of Object.values(networkInterfaces())) {
  for (const net of nets ?? []) {
    if (net.family === "IPv4" && !net.internal) devOrigins.add(net.address);
  }
}

const nextConfig: NextConfig = {
  async redirects() {
    return [{ source: "/", destination: "/inbox", permanent: false }];
  },
  allowedDevOrigins: [...devOrigins],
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
