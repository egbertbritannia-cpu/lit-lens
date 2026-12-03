import { spawnSync } from "node:child_process";
import path from "node:path";
import { defineConfig } from "@playwright/test";

// Ensure localhost/127.0.0.1 bypasses any ambient HTTP(S)_PROXY during local E2E runs.
const noProxyHosts = ["127.0.0.1", "localhost"];
const existingNoProxy = (process.env.NO_PROXY || process.env.no_proxy || "")
  .split(",")
  .map((s) => s.trim())
  .filter(Boolean);
const mergedNoProxy = Array.from(new Set([...existingNoProxy, ...noProxyHosts])).join(",");
process.env.NO_PROXY = mergedNoProxy;
process.env.no_proxy = mergedNoProxy;

function toWslPath(winPath: string): string {
  return winPath
    .replace(/^([A-Za-z]):/, (_, drive: string) => `/mnt/${drive.toLowerCase()}`)
    .replace(/\\/g, "/");
}

function resolveBackendCommand(): string {
  const harnessPath = path.resolve(__dirname, "../slr/scripts/e2e_harness.py");
  if (process.platform === "win32") {
    const winPython = path.resolve(__dirname, "../slr/.venv/Scripts/python.exe");
    const check = spawnSync(winPython, ["-c", "import fitz, uvicorn"], {
      stdio: "ignore",
    });
    if (check.status === 0) {
      return `"${winPython}" "${harnessPath}"`;
    }
    const wslHarness = toWslPath(harnessPath);
    return `wsl -e bash -lc "$HOME/.cache/slr_wsl_venv/bin/python '${wslHarness}'"`;
  }
  const unixPython = path.resolve(__dirname, "../slr/.venv/bin/python");
  return `"${unixPython}" "${harnessPath}"`;
}

const skipWebServer = process.env.PLAYWRIGHT_SKIP_WEBSERVER === "1";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://localhost:3000",
    trace: "on-first-retry",
    acceptDownloads: true,
  },
  webServer: skipWebServer
    ? undefined
    : [
        {
          command: resolveBackendCommand(),
          url: "http://127.0.0.1:8000/health",
          reuseExistingServer: process.env.PLAYWRIGHT_REUSE_SERVER === "1",
          timeout: 30_000,
        },
        {
          command: "npm run start",
          url: "http://127.0.0.1:3000",
          reuseExistingServer: process.env.PLAYWRIGHT_REUSE_SERVER === "1",
          timeout: 30_000,
        },
      ],
});
