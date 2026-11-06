import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

// jsdom doesn't apply index.css, so a styling regression - a deleted token, a
// glass class swapped back to an opaque fill - would sail through the
// behaviour tests. This pins the stylesheet half of the glass contract; the
// component half (the surfaces still carry the classes) is src/glass.test.tsx.

const css = readFileSync(path.resolve(import.meta.dirname, "../src/index.css"), "utf-8")

/** The declarations of the top-level rule `selector { ... }` (rules start in column 0). */
function rule(selector: string): string {
  const start = css.indexOf(`
${selector} {`)
  if (start === -1) throw new Error(`no rule for ${selector} in index.css`)
  return css.slice(start, css.indexOf("}", start))
}

describe("the glass stylesheet", () => {
  const TOKENS = ["--glass-bg", "--glass-bg-strong", "--glass-edge", "--glass-highlight", "--glass-shadow", "--glow-1", "--glow-2", "--glow-3"]

  it("defines every glass token for BOTH themes, so dark mode can't silently fall back to light values", () => {
    for (const token of TOKENS) {
      expect(rule(":root"), `${token} in :root`).toContain(`${token}:`)
      expect(rule(".dark"), `${token} in .dark`).toContain(`${token}:`)
    }
  })

  it("keeps the surfaces translucent: no fully opaque fill in either theme", () => {
    for (const block of [rule(":root"), rule(".dark")]) {
      for (const token of ["--glass-bg", "--glass-bg-strong"]) {
        const value = block.match(new RegExp(`${token}:\\s*oklch\\(([^)]*)\\)`))?.[1] ?? ""
        const alpha = Number(value.split("/")[1]?.replace("%", "")) // "1 0 0 / 58%" -> 58
        expect(alpha, `${token} alpha`).toBeGreaterThan(0)
        expect(alpha, `${token} alpha`).toBeLessThan(100)
      }
    }
  })

  it("blurs behind every glass class, with the -webkit- prefix Safari still needs", () => {
    for (const name of [".glass", ".glass-strong", ".glass-bar"]) {
      expect(css, name).toContain(name)
    }
    const shared = css.match(/\.glass,\s*\.glass-strong,\s*\.glass-bar\s*\{([^}]*)\}/)?.[1] ?? ""
    expect(shared).toMatch(/(?<!-webkit-)backdrop-filter:\s*blur\(/)
    expect(shared).toContain("-webkit-backdrop-filter: blur(")
    expect(css).toMatch(/\.glass-strong\s*\{[^}]*backdrop-filter:\s*blur\(28px\)/) // floating layers blur harder than cards
  })

  it("paints the colour field the glass frosts, fixed to the viewport", () => {
    const body = css.match(/background-image:[^;]*;/)?.[0] ?? ""
    for (const glow of ["--glow-1", "--glow-2", "--glow-3"]) expect(body).toContain(`var(${glow})`)
    expect(css).toContain("background-attachment: fixed")
  })

  it("stays legible without backdrop-filter or when the user asks for less transparency", () => {
    expect(css).toMatch(/@supports not \(\(backdrop-filter: blur\(1px\)\) or \(-webkit-backdrop-filter: blur\(1px\)\)\)/)
    const reduced = css.slice(css.indexOf("@media (prefers-reduced-transparency: reduce)"))
    expect(reduced).toContain("backdrop-filter: none")
    expect(reduced).toContain("background-color: var(--card)")
    expect(reduced).toContain("background-color: var(--popover)")
  })

  it("lives in the components layer, so a utility on the same element (hover:bg-muted) still wins", () => {
    const layer = css.slice(css.indexOf("@layer components"))
    expect(layer.indexOf(".glass-strong")).toBeGreaterThan(-1)
  })
})
