import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    env: { VITE_USE_MOCK: "true" },
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
  },
});
