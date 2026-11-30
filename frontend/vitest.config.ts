import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "node",
    environmentMatchGlobs: [
      ["**/*.test.tsx", "jsdom"],
      ["**/cartStore.test.ts", "jsdom"],
    ],
    minWorkers: 1,
    maxWorkers: 2,
    clearMocks: true,
    globals: true,
    setupFiles: "./src/tests/setup.ts",
  },
});
