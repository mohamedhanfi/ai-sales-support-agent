// @vitest-environment node
/**
 * Framing rules served by Next.js (SID 11), asserted on real HTTP responses.
 *
 * Next refuses a second dev server in the same directory, and the developer's
 * own server is usually running, so each block boots its server in a throwaway
 * copy of the project nested inside it. `WIDGET_ALLOWED_ORIGINS` is read when
 * the config loads, hence one server per configuration.
 */

import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

const frontendDir = fileURLToPath(new URL("..", import.meta.url));
const nextBin = path.join(frontendDir, "node_modules", "next", "dist", "bin", "next");

const READY_TIMEOUT_MS = 200000;
const POLL_MS = 1000;

type Server = { child: ChildProcess; origin: string; dir: string };

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function copyProject(): string {
  // Inside the real project so `next` resolves through the existing
  // node_modules; a copy elsewhere is outside Turbopack's workspace root.
  const dir = fs.mkdtempSync(path.join(frontendDir, ".framing-"));
  fs.cpSync(path.join(frontendDir, "src"), path.join(dir, "src"), {
    recursive: true,
  });
  for (const file of ["next.config.ts", "package.json", "tsconfig.json", "next-env.d.ts"]) {
    const source = path.join(frontendDir, file);
    if (fs.existsSync(source)) fs.copyFileSync(source, path.join(dir, file));
  }
  return dir;
}

function removeProject(dir: string): void {
  fs.rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
}

async function startServer(port: number, env: Record<string, string>): Promise<Server> {
  const dir = copyProject();
  const log = fs.openSync(path.join(dir, "server.log"), "a");
  const child = spawn(process.execPath, [nextBin, "dev", "--port", String(port)], {
    cwd: dir,
    env: { ...process.env, ...env },
    stdio: ["ignore", log, log],
  });
  const origin = `http://127.0.0.1:${port}`;
  const deadline = Date.now() + READY_TIMEOUT_MS;

  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      const output = fs.readFileSync(path.join(dir, "server.log"), "utf8");
      removeProject(dir);
      throw new Error(`next dev exited with code ${child.exitCode}:\n${output}`);
    }
    try {
      const response = await fetch(`${origin}/widget`, { redirect: "manual" });
      if (response.status === 200) {
        fs.closeSync(log);
        return { child, origin, dir };
      }
    } catch {
      // Not listening yet.
    }
    await sleep(POLL_MS);
  }
  stopServer(child);
  removeProject(dir);
  throw new Error(`next dev did not become ready on port ${port}`);
}

function stopServer(child: ChildProcess): void {
  if (child.pid === undefined || child.exitCode !== null) return;
  if (process.platform === "win32") {
    // next dev spawns workers; kill the whole tree so the port is released.
    spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    return;
  }
  child.kill("SIGTERM");
}

async function headersFor(origin: string, route: string): Promise<Headers> {
  const response = await fetch(`${origin}${route}`, { redirect: "manual" });
  expect(response.status, `${route} should answer directly`).toBe(200);
  return response.headers;
}

describe("default configuration", () => {
  let server: Server;

  beforeAll(async () => {
    server = await startServer(3110, { WIDGET_ALLOWED_ORIGINS: "" });
  }, 240000);

  afterAll(async () => {
    stopServer(server.child);
    await sleep(1500);
    removeProject(server.dir);
  });

  it("never lets the dashboard be framed", async () => {
    const headers = await headersFor(server.origin, "/inbox");
    expect(headers.get("content-security-policy")).toBe("frame-ancestors 'none'");
    expect(headers.get("x-frame-options")).toBe("DENY");
  });

  it("never lets the demo store page be framed", async () => {
    const headers = await headersFor(server.origin, "/demo-store");
    expect(headers.get("content-security-policy")).toBe("frame-ancestors 'none'");
    expect(headers.get("x-frame-options")).toBe("DENY");
  });

  it("lets the widget be framed only by its own origin", async () => {
    const headers = await headersFor(server.origin, "/widget");
    expect(headers.get("content-security-policy")).toBe("frame-ancestors 'self'");
    expect(headers.get("x-frame-options")).toBe("SAMEORIGIN");
  });

  it("keeps the login page unframeable", async () => {
    const headers = await headersFor(server.origin, "/login");
    expect(headers.get("content-security-policy")).toBe("frame-ancestors 'none'");
    expect(headers.get("x-frame-options")).toBe("DENY");
  });
});

describe("WIDGET_ALLOWED_ORIGINS", () => {
  let server: Server;
  const allowed = "https://store.example.com,https://partner.example.com";

  beforeAll(async () => {
    server = await startServer(3111, { WIDGET_ALLOWED_ORIGINS: allowed });
  }, 240000);

  afterAll(async () => {
    stopServer(server.child);
    await sleep(1500);
    removeProject(server.dir);
  });

  it("adds every configured store origin to the widget allowlist", async () => {
    const csp = (await headersFor(server.origin, "/widget")).get(
      "content-security-policy",
    );
    expect(csp).toBe(
      "frame-ancestors 'self' https://store.example.com https://partner.example.com",
    );
  });

  it("does not allow an origin that is not configured", async () => {
    const csp = (await headersFor(server.origin, "/widget")).get(
      "content-security-policy",
    );
    expect(csp).not.toContain("https://evil.example.com");
    expect(csp).not.toContain("*");
  });

  it("still refuses to let the dashboard be framed", async () => {
    const headers = await headersFor(server.origin, "/inbox");
    expect(headers.get("content-security-policy")).toBe("frame-ancestors 'none'");
    expect(headers.get("x-frame-options")).toBe("DENY");
  });
});