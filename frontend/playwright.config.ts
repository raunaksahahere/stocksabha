import { defineConfig, devices } from "@playwright/test";

// End-to-end tests against the real backend (real NSE snapshot, rule-based mode) and a production build.
const API = "http://127.0.0.1:8010";
const WEB = "http://127.0.0.1:4183";
const PY = process.env.PW_PYTHON ?? "python";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: { baseURL: WEB, trace: "retain-on-failure" },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}) },
    },
  ],
  webServer: [
    {
      command: `${PY} -m uvicorn app.main:app --host 127.0.0.1 --port 8010`,
      cwd: "../backend",
      url: `${API}/health`,
      env: { DATA_DIR: "data/real", LLM_BASE_URL: "", CORS_ORIGINS: WEB },
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
    },
    {
      command: `npx vite build --mode e2e && npx vite preview --host 127.0.0.1 --port 4183 --strictPort`,
      env: { VITE_API_BASE_URL: API },
      url: WEB,
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
    },
  ],
});
