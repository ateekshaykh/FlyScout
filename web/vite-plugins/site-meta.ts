import type { Plugin } from "vite"

/**
 * Link-preview tags that need an ABSOLUTE URL on the deployed domain
 * (og:image, og:url, canonical, twitter:image). Crawlers (Slack, iMessage,
 * X, WhatsApp, ...) read the static HTML only and ignore relative image paths,
 * and the domain isn't known until deploy time - so these are injected at
 * build time from VITE_SITE_URL, and simply absent when it isn't set (rather
 * than guessing a domain). The domain-independent tags live in index.html.
 */

/** "https://flyscout.example/" -> "https://flyscout.example". Keeps a deploy
 * path ("https://x.com/app"), drops any query/hash. null for anything that
 * isn't a usable http(s) URL. */
export function normalizeSiteUrl(raw: string | undefined): string | null {
  if (!raw || !raw.trim()) return null
  let url: URL
  try {
    url = new URL(raw.trim())
  } catch {
    return null
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`
}

function escapeAttribute(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
}

const IMAGE_ALT = "FlyScout: an AI flight search copilot, showing a flight card with the cheapest and fastest fare."

/** The tags for a normalized site URL. The image is public/og-image.png, 1200x630. */
export function siteMetaTags(siteUrl: string): string {
  const e = escapeAttribute
  const home = `${siteUrl}/`
  const image = `${siteUrl}/og-image.png`
  return [
    `<link rel="canonical" href="${e(home)}" />`,
    `<meta property="og:url" content="${e(home)}" />`,
    `<meta property="og:image" content="${e(image)}" />`,
    `<meta property="og:image:type" content="image/png" />`,
    `<meta property="og:image:width" content="1200" />`,
    `<meta property="og:image:height" content="630" />`,
    `<meta property="og:image:alt" content="${e(IMAGE_ALT)}" />`,
    `<meta name="twitter:image" content="${e(image)}" />`,
    `<meta name="twitter:image:alt" content="${e(IMAGE_ALT)}" />`,
  ].join("\n    ")
}

const SMALL_CARD = '<meta name="twitter:card" content="summary" />'
const LARGE_CARD = '<meta name="twitter:card" content="summary_large_image" />'

/** Adds the tags to index.html (and upgrades the X/Twitter card to the large
 * image variant, since there is now an image to show). With no site URL the
 * HTML comes back untouched. */
export function injectSiteMeta(html: string, siteUrl: string | null): string {
  if (!siteUrl) return html
  return html.replace(SMALL_CARD, LARGE_CARD).replace("</head>", `    ${siteMetaTags(siteUrl)}\n  </head>`)
}

export function siteMeta(rawSiteUrl: string | undefined): Plugin {
  const siteUrl = normalizeSiteUrl(rawSiteUrl)
  if (rawSiteUrl && rawSiteUrl.trim() && !siteUrl) {
    console.warn(`[site-meta] VITE_SITE_URL="${rawSiteUrl}" isn't a valid http(s) URL - skipping og:image / og:url / canonical.`)
  }
  return {
    name: "flyscout-site-meta",
    transformIndexHtml: { order: "post", handler: (html) => injectSiteMeta(html, siteUrl) },
  }
}
