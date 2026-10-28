/**
 * A URL is only ever turned into a clickable link if it's an absolute http(s)
 * address. Booking links and seller URLs come from the server (and, for chat
 * history, from the database), and assistant replies are model output - so none
 * of them are trusted. A `javascript:` or `data:` href would run script in this
 * app's own origin, where the login token lives.
 *
 * Returns the normalized URL, or null if it isn't safe to link to. The URL
 * parser also strips the tabs/newlines and case tricks that scheme filters
 * based on string matching miss (`java\tscript:`, `JaVaScRiPt:`).
 */
export function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value) return null
  let url: URL
  try {
    url = new URL(value.trim())
  } catch {
    return null // relative paths, "//host", and anything unparseable
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null
  if (!url.hostname) return null
  return url.href
}
