import { describe, expect, it } from "vitest"

import { safeExternalUrl } from "./safeUrl"

describe("safeExternalUrl", () => {
  it.each([
    ["https://www.goindigo.in/book?x=1&y=2", "https://www.goindigo.in/book?x=1&y=2"],
    ["http://staging.vendor.example/pay", "http://staging.vendor.example/pay"],
    ["HTTPS://WWW.EXAMPLE.COM/UPPER", "https://www.example.com/UPPER"],
    ["  https://padded.example/x  ", "https://padded.example/x"],
    ["https://host.example:8443/p?q=1#frag", "https://host.example:8443/p?q=1#frag"],
  ])("allows %s", (input, normalized) => {
    expect(safeExternalUrl(input)).toBe(normalized)
  })

  it.each([
    "javascript:alert(document.cookie)",
    "JaVaScRiPt:alert(1)",
    "java\tscript:alert(1)", // a tab inside the scheme is stripped by the URL parser
    "java\nscript:alert(1)",
    "  javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "blob:https://example.com/uuid",
    "file:///etc/passwd",
    "ftp://files.example/x",
    "mailto:someone@example.com",
    "//evil.example/protocol-relative",
    "/just/a/path",
    "relative/path",
    "https://",
    "",
    "   ",
    "not a url",
  ])("refuses %j", (input) => {
    expect(safeExternalUrl(input)).toBeNull()
  })

  it("treats missing values as not linkable", () => {
    expect(safeExternalUrl(null)).toBeNull()
    expect(safeExternalUrl(undefined)).toBeNull()
  })
})
