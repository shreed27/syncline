import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// The dashboard on its in-memory demo backend: no Firebase, no network, whatever .env says.
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@shared": fileURLToPath(new URL("./shared", import.meta.url)) } },
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "http://localhost:5173/app/" } },
    include: ["tests/**/*.test.tsx"],
    setupFiles: ["tests/setup.ts"],
    env: { VITE_FIREBASE_API_KEY: "", VITE_FIREBASE_PROJECT_ID: "", VITE_PREVIEW: "" },
    testTimeout: 20_000,
    css: false,
  },
});
