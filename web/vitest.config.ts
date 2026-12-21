import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Unit tests for the gallery logic in src/lib run in node. A component test (*.test.tsx) opts into a
// DOM with `// @vitest-environment jsdom` on its first line and renders with @testing-library/react.
export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "node",
  },
});
