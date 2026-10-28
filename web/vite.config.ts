import path from "path"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"
import { loadEnv } from "vite"
import { defineConfig } from "vitest/config"

import { siteMeta } from "./vite-plugins/site-meta.ts"

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // VITE_SITE_URL (e.g. https://flyscout.example) switches on the absolute-URL
  // link-preview tags - see vite-plugins/site-meta.ts.
  const env = loadEnv(mode, process.cwd(), "VITE_")

  return {
    plugins: [react(), tailwindcss(), siteMeta(env.VITE_SITE_URL)],
    resolve: {
      alias: {
        "@": path.resolve(import.meta.dirname, "./src"),
      },
    },
    server: {
      port: 5173,
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      // Explicit imports from "vitest" in each test, rather than globals.
      globals: false,
      // Tests mutate localStorage and axios defaults; isolate between files.
      isolate: true,
      // jsdom + many parallel workers (and coverage) can make the first test in a
      // file slow on a busy CI runner; the 5s default flakes without meaning anything.
      testTimeout: 15_000,
      coverage: {
        provider: "v8",
        // Everything that ships, whether or not a test happens to import it
        // (without `include`, untested files would silently not count at all).
        include: ["src/**/*.{ts,tsx}", "vite-plugins/**/*.ts"],
        exclude: [
          "**/*.test.{ts,tsx}",
          "src/test/**",
          "src/main.tsx", // just mounts <App/>
          "src/vite-env.d.ts",
          "src/components/ui/**", // shadcn/ui primitives: third-party-style generated code
        ],
        reporter: ["text", "html"],
        // A floor just under today's numbers (~98% lines, ~91% branches), so
        // coverage can only ratchet UP. Raise these as it rises; never lower
        // one to make a red build green.
        thresholds: { lines: 95, statements: 94, functions: 94, branches: 85 },
      },
    },
  }
})
