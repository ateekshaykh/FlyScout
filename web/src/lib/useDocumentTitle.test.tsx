import { renderHook } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { useDocumentTitle } from "./useDocumentTitle"

describe("useDocumentTitle", () => {
  it("sets the tab title", () => {
    renderHook(() => useDocumentTitle("Sign in - FlyScout"))
    expect(document.title).toBe("Sign in - FlyScout")
  })

  it("follows changes", () => {
    const { rerender } = renderHook(({ title }) => useDocumentTitle(title), { initialProps: { title: "A" } })
    expect(document.title).toBe("A")
    rerender({ title: "B" })
    expect(document.title).toBe("B")
  })
})
