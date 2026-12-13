import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  test: {
    environment: "jsdom",
    // An opaque origin makes localStorage throw, and the widget stores its
    // session token there.
    environmentOptions: { jsdom: { url: "http://localhost:3000" } },
    // Node defines its own localStorage global, which makes vitest skip the
    // jsdom one. Turning it off lets the browser implementation through.
    execArgv: ["--no-experimental-webstorage"],
    setupFiles: ["./vitest.setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    testTimeout: 20000,
    hookTimeout: 240000,
  },
});