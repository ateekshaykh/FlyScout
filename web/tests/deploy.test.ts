import { spawnSync } from "node:child_process"
import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * Guards for the deployed container's security posture: the nginx config
 * template (security headers + Content-Security-Policy) and the entrypoint
 * script that fills in the API address. They can't run nginx here, so these
 * pin the properties that matter and the footguns that would silently undo
 * them. (The real thing was also verified in a browser against the built image.)
 */

const WEB = path.resolve(import.meta.dirname, "..")
const template = readFileSync(path.join(WEB, "nginx.conf.template"), "utf-8")
const dockerfile = readFileSync(path.join(WEB, "Dockerfile"), "utf-8")
const envshPath = path.join(WEB, "docker-entrypoint.d", "16-api-origins.envsh")

function cspDirectives(): Record<string, string[]> {
  const value = template.match(/add_header Content-Security-Policy "([^"]+)"/)?.[1]
  expect(value, "the template must set a Content-Security-Policy").toBeTruthy()
  return Object.fromEntries(
    value!.split(";").map((part) => {
      const [name, ...sources] = part.trim().split(/\s+/)
      return [name, sources]
    }),
  )
}

describe("Content-Security-Policy", () => {
  const csp = cspDirectives()

  it("only ever runs the app's own bundled scripts - no inline, no eval, no other hosts", () => {
    expect(csp["script-src"]).toEqual(["'self'"])
  })

  it("denies by default", () => {
    expect(csp["default-src"]).toEqual(["'self'"])
  })

  it("allows no inline styles either", () => {
    expect(csp["style-src"]).toEqual(["'self'"])
  })

  it("lets the page talk only to itself and the configured API (HTTP and WebSocket), so a stolen token has nowhere to go", () => {
    expect(csp["connect-src"]).toEqual(["'self'", "${API_ORIGIN}", "${API_WS_ORIGIN}"])
  })

  it("forbids framing, plugins, and base-tag or form hijacking", () => {
    expect(csp["frame-ancestors"]).toEqual(["'none'"])
    expect(csp["object-src"]).toEqual(["'none'"])
    expect(csp["base-uri"]).toEqual(["'self'"])
    expect(csp["form-action"]).toEqual(["'self'"])
  })

  it("still allows airline and seller logos from https hosts, and the bundled font", () => {
    expect(csp["img-src"]).toContain("https:")
    expect(csp["font-src"]).toEqual(["'self'"])
  })

  it("never weakens itself with a wildcard, unsafe-inline, unsafe-eval or a data: script", () => {
    const whole = JSON.stringify(csp)
    expect(whole).not.toContain("'unsafe-eval'")
    expect(whole).not.toContain("'unsafe-inline'")
    expect(whole).not.toMatch(/"\*"/)
    expect(csp["script-src"]).not.toContain("data:")
  })
})

describe("the other security headers", () => {
  const headers = [...template.matchAll(/^\s*add_header\s+(\S+)\s+"([^"]*)"\s*(always)?\s*;/gm)].map((m) => ({ name: m[1], value: m[2], always: m[3] === "always" }))
  const byName = (name: string) => headers.find((h) => h.name === name)

  it("sets nosniff, frame denial, a referrer policy and a permissions policy", () => {
    expect(byName("X-Content-Type-Options")?.value).toBe("nosniff")
    expect(byName("X-Frame-Options")?.value).toBe("DENY")
    expect(byName("Referrer-Policy")?.value).toBe("strict-origin-when-cross-origin")
    expect(byName("Permissions-Policy")?.value).toMatch(/camera=\(\)/)
    expect(byName("Permissions-Policy")?.value).toMatch(/microphone=\(\)/)
  })

  it("sends every one of them on error responses too ('always')", () => {
    expect(headers.length).toBeGreaterThanOrEqual(6)
    for (const header of headers) expect(header.always, `${header.name} needs 'always'`).toBe(true)
  })

  it("hides the nginx version", () => {
    expect(template).toMatch(/server_tokens\s+off\s*;/)
  })

  it("defines headers ONLY at server level: nginx drops every inherited add_header once a location sets one of its own", () => {
    const locations = [...template.matchAll(/location\s+[^{]+\{([^}]*)\}/g)].map((m) => m[1])
    expect(locations.length).toBeGreaterThan(0)
    for (const body of locations) expect(body).not.toContain("add_header")
  })

  it("keeps the SPA fallback, so a refresh on /dashboard/<id> still serves the app", () => {
    expect(template).toMatch(/try_files\s+\$uri\s+\$uri\/\s+\/index\.html\s*;/)
  })
})

describe("template placeholders", () => {
  it("uses only the two variables the entrypoint script provides, and leaves nginx's own $variables alone", () => {
    const used = new Set([...template.matchAll(/\$\{(\w+)\}/g)].map((m) => m[1]))
    expect([...used].sort()).toEqual(["API_ORIGIN", "API_WS_ORIGIN"])
  })
})

describe("the image", () => {
  it("installs the template where the nginx image renders it, and the script where it sources it", () => {
    expect(dockerfile).toContain("COPY nginx.conf.template /etc/nginx/templates/default.conf.template")
    expect(dockerfile).toMatch(/COPY --chmod=755 docker-entrypoint\.d\/16-api-origins\.envsh \/docker-entrypoint\.d\/16-api-origins\.envsh/)
  })

  it("defaults API_ORIGIN to the local backend, matching the frontend's own default", () => {
    expect(dockerfile).toContain("ENV API_ORIGIN=http://127.0.0.1:8000")
  })

  it("sorts the script before the step that renders templates (20-)", () => {
    const inRunOrder = ["16-api-origins.envsh", "20-envsubst-on-templates.sh"] // the entrypoint runs /docker-entrypoint.d in sorted order
    expect([...inRunOrder].sort()).toEqual(inRunOrder)
  })
})

describe("16-api-origins.envsh", () => {
  const hasSh = spawnSync("sh", ["-c", "true"]).status === 0

  /** Sources the script the way the nginx entrypoint does, then prints what it exported. */
  function run(apiOrigin: string | undefined) {
    const env: Record<string, string> = { PATH: process.env.PATH ?? "" }
    if (apiOrigin !== undefined) env.API_ORIGIN = apiOrigin
    const result = spawnSync("sh", ["-c", `set -e; . "${envshPath.replace(/\\/g, "/")}"; echo "$API_ORIGIN|$API_WS_ORIGIN"`], { env, encoding: "utf-8" })
    return { status: result.status, out: result.stdout.trim(), err: result.stderr }
  }

  it.skipIf(!hasSh)("derives wss:// from https:// and ws:// from http://", () => {
    expect(run("https://api.example.com").out).toBe("https://api.example.com|wss://api.example.com")
    expect(run("http://127.0.0.1:8000").out).toBe("http://127.0.0.1:8000|ws://127.0.0.1:8000")
  })

  it.skipIf(!hasSh)("tolerates a trailing slash and keeps a port", () => {
    expect(run("https://api.example.com:8443/").out).toBe("https://api.example.com:8443|wss://api.example.com:8443")
  })

  it.skipIf(!hasSh)("refuses to start with an origin that isn't http(s), rather than rendering a broken policy", () => {
    const result = run("api.example.com")
    expect(result.status).not.toBe(0)
    expect(result.err).toMatch(/must start with http/)
  })

  it.skipIf(!hasSh)("refuses to start with no API_ORIGIN at all", () => {
    const result = run(undefined)
    expect(result.status).not.toBe(0)
    expect(result.err).toMatch(/API_ORIGIN must be set/)
  })
})
