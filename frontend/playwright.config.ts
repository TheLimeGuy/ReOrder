import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const port = Number(process.env.E2E_PORT ?? "8765");
const baseURL = `http://127.0.0.1:${port}`;

function resolvePython(): string {
  if (process.env.E2E_PYTHON) return process.env.E2E_PYTHON;
  const repoVenv = path.resolve(__dirname, "../backend/.venv/bin/python");
  if (fs.existsSync(repoVenv)) return repoVenv;
  return "python3";
}

const serverScript = path.resolve(__dirname, "e2e/run_e2e_server.py");

export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.spec\.ts/,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
  },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI
    ? [["list"], ["html", { open: "never" }]]
    : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    acceptDownloads: true,
  },
  webServer: {
    command: `"${resolvePython()}" "${serverScript}"`,
    url: `${baseURL}/api/health`,
    reuseExistingServer: false,
    timeout: 30_000,
    env: {
      ...process.env,
      E2E_PORT: String(port),
      ADMIN_USERNAME: process.env.ADMIN_USERNAME ?? "e2e_admin",
      ADMIN_PASSWORD: process.env.ADMIN_PASSWORD ?? "e2e-local-only-pass",
      SERVE_FRONTEND: "true",
    },
  },
});
