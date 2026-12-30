/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Ports are owned by src/dnd/config.py (DEFAULT_PORT, DEFAULT_DEV_PORT). These defaults must
// match it; tests/test_config.py checks that they do and src/viteConfig.test.ts evaluates this
// config. Override with DND_PORT / DND_DEV_PORT.
const DEFAULT_BACKEND_PORT = 8420;
const DEFAULT_DEV_PORT = 4420;

function portFromEnv(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === "") return fallback;
  const value = Number(raw);
  if (!Number.isInteger(value) || value < 1 || value > 65535) {
    throw new Error(`${name} must be a port number between 1 and 65535`);
  }
  return value;
}

const backendPort = portFromEnv("DND_PORT", DEFAULT_BACKEND_PORT);
const devPort = portFromEnv("DND_DEV_PORT", DEFAULT_DEV_PORT);
const backend = `http://127.0.0.1:${backendPort}`;

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: devPort,
    strictPort: true,
    proxy: {
      "/api": { target: backend, changeOrigin: false },
      "/ws": { target: backend.replace("http://", "ws://"), ws: true },
    },
  },
  test: {
    environment: "node",
    // Component tests (*.test.tsx) render into a DOM and drive it like a user.
    environmentMatchGlobs: [["src/**/*.test.tsx", "jsdom"]],
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
