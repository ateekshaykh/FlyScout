import { readFileSync, statSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import { injectSiteMeta, normalizeSiteUrl, siteMeta, siteMetaTags } from "./site-meta.ts"

const WEB = path.resolve(import.meta.dirname, "..")
const html = readFileSync(path.join(WEB, "index.html"), "utf-8")

describe("normalizeSiteUrl", () => {
  it("accepts an https origin, with or without a trailing slash", () => {
    expect(normalizeSiteUrl("https://flyscout.example")).toBe("https://flyscout.example")
    expect(normalizeSiteUrl("https://flyscout.example/")).toBe("https://flyscout.example")
    expect(normalizeSiteUrl("  https://flyscout.example/  ")).toBe("https://flyscout.example")
  })
  it("keeps a deploy sub-path but drops the query and hash", () => {
    expect(normalizeSiteUrl("https://example.com/apps/flyscout/")).toBe("https://example.com/apps/flyscout")
    expect(normalizeSiteUrl("https://example.com/?utm=1#top")).toBe("https://example.com")
  })
  it("allows http (a staging box) and keeps a port", () => {
    expect(normalizeSiteUrl("http://staging.local:8080")).toBe("http://staging.local:8080")
  })
  it("rejects anything that isn't a usable http(s) URL", () => {
    for (const bad of [undefined, "", "   ", "flyscout.example", "ftp://example.com", "javascript:alert(1)", "not a url"]) {
      expect(normalizeSiteUrl(bad)).toBeNull()
    }
  })
})

describe("siteMetaTags", () => {
  const tags = siteMetaTags("https://flyscout.example")

  it("points og:image / twitter:image at the absolute image URL", () => {
    expect(tags).toContain('<meta property="og:image" content="https://flyscout.example/og-image.png" />')
    expect(tags).toContain('<meta name="twitter:image" content="https://flyscout.example/og-image.png" />')
  })
  it("sets og:url and canonical to the site root", () => {
    expect(tags).toContain('<meta property="og:url" content="https://flyscout.example/" />')
    expect(tags).toContain('<link rel="canonical" href="https://flyscout.example/" />')
  })
  it("declares the image's type, size and alt text (so crawlers don't have to download it first)", () => {
    expect(tags).toContain('content="image/png"')
    expect(tags).toContain('property="og:image:width" content="1200"')
    expect(tags).toContain('property="og:image:height" content="630"')
    expect(tags).toMatch(/og:image:alt" content="FlyScout/)
  })
  it("builds URLs under a sub-path correctly", () => {
    expect(siteMetaTags("https://example.com/app")).toContain('content="https://example.com/app/og-image.png"')
  })
  it("escapes attribute-breaking characters instead of injecting markup", () => {
    const hostile = siteMetaTags('https://example.com/a"><script>x</script>')
    expect(hostile).not.toContain("<script>")
    expect(hostile).not.toContain('"><')
  })
})

describe("injectSiteMeta", () => {
  it("leaves the HTML untouched when there is no site URL", () => {
    expect(injectSiteMeta(html, null)).toBe(html)
  })

  it("adds the tags inside <head> and upgrades the X card to the large image", () => {
    const out = injectSiteMeta(html, "https://flyscout.example")
    const head = out.slice(0, out.indexOf("</head>"))
    expect(head).toContain('property="og:image" content="https://flyscout.example/og-image.png"')
    expect(head).toContain('<meta name="twitter:card" content="summary_large_image" />')
    expect(out).not.toContain('<meta name="twitter:card" content="summary" />')
    expect(out.match(/twitter:card/g)).toHaveLength(1)
  })

  it("works on the real index.html (guards the card tag the plugin rewrites)", () => {
    expect(html).toContain('<meta name="twitter:card" content="summary" />')
    expect(html.match(/<\/head>/g)).toHaveLength(1)
  })

  it("doesn't duplicate tags that index.html already carries", () => {
    const out = injectSiteMeta(html, "https://flyscout.example")
    for (const tag of ['property="og:image"', 'property="og:url"', 'rel="canonical"', 'name="twitter:image"']) {
      expect(out.split(tag)).toHaveLength(2) // exactly one occurrence
    }
  })
})

describe("the Vite plugin", () => {
  type Hook = { handler: (html: string) => string }
  const run = (url: string | undefined) => (siteMeta(url).transformIndexHtml as unknown as Hook).handler(html)

  it("injects when VITE_SITE_URL is valid, and does nothing when it is unset or invalid", () => {
    expect(run("https://flyscout.example")).toContain("og:image")
    expect(run(undefined)).toBe(html)
    expect(run("not a url")).toBe(html) // a bad value never breaks the build
  })
})

describe("static link-preview tags in index.html", () => {
  it("carry everything that doesn't depend on the domain", () => {
    for (const needle of ['property="og:type"', 'property="og:site_name"', 'property="og:title"', 'property="og:description"', 'name="description"', 'rel="apple-touch-icon"']) {
      expect(html).toContain(needle)
    }
  })
  it("do NOT guess a domain: og:image / og:url / canonical are only ever injected", () => {
    const head = html.slice(0, html.indexOf("</head>"))
    expect(head).not.toMatch(/<meta[^>]*property="og:image"/)
    expect(head).not.toMatch(/<meta[^>]*property="og:url"/)
    expect(head).not.toMatch(/<link[^>]*rel="canonical"/)
  })
})

describe("generated image assets", () => {
  function pngSize(file: string) {
    const bytes = readFileSync(path.join(WEB, "public", file))
    expect(bytes.subarray(0, 8).toString("hex")).toBe("89504e470d0a1a0a") // PNG signature
    return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) } // IHDR
  }

  it("og-image.png is a 1200x630 PNG, as the tags claim, and small enough for messaging apps", () => {
    expect(pngSize("og-image.png")).toEqual({ width: 1200, height: 630 })
    expect(statSync(path.join(WEB, "public", "og-image.png")).size).toBeLessThan(300 * 1024)
  })

  it("apple-touch-icon.png is 180x180", () => {
    expect(pngSize("apple-touch-icon.png")).toEqual({ width: 180, height: 180 })
  })
})
