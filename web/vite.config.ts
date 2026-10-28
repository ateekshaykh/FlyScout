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
    },
  }
})
