import { afterEach, describe, expect, it, vi } from "vitest";
import type { UserConfig } from "vite";

// Evaluates the real vite.config.ts: the dev server and proxy ports come from DND_DEV_PORT and
// DND_PORT, falling back to the defaults owned by src/dnd/config.py (4420 and 8420).
async function loadConfig(): Promise<UserConfig> {
  vi.resetModules();
  const module = await import("../vite.config");
  return module.default as UserConfig;
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("vite.config", () => {
  it("binds the dev server to loopback on the default ports", async () => {
    vi.stubEnv("DND_PORT", "");
    vi.stubEnv("DND_DEV_PORT", "");
    const config = await loadConfig();
    expect(config.server?.host).toBe("127.0.0.1");
    expect(config.server?.port).toBe(4420);
    expect(config.server?.strictPort).toBe(true);
    const proxy = config.server?.proxy as Record<string, { target: string }>;
    expect(proxy["/api"].target).toBe("http://127.0.0.1:8420");
    expect(proxy["/ws"].target).toBe("ws://127.0.0.1:8420");
  });

  it("reads both ports from the environment", async () => {
    vi.stubEnv("DND_PORT", "9000");
    vi.stubEnv("DND_DEV_PORT", "5000");
    const config = await loadConfig();
    expect(config.server?.port).toBe(5000);
    const proxy = config.server?.proxy as Record<string, { target: string }>;
    expect(proxy["/api"].target).toBe("http://127.0.0.1:9000");
  });

  it("refuses a port that is out of range", async () => {
    vi.stubEnv("DND_PORT", "70000");
    await expect(loadConfig()).rejects.toThrow(/DND_PORT/);
  });
});
