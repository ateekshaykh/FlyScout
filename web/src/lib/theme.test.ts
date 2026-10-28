import { beforeEach, describe, expect, it, vi } from "vitest"

import { applyTheme, getStoredTheme } from "./theme"

beforeEach(() => {
  localStorage.clear()
  document.documentElement.classList.remove("dark")
})

describe("getStoredTheme", () => {
  it("defaults to light", () => {
    expect(getStoredTheme()).toBe("light")
  })
  it("reads a stored choice", () => {
    localStorage.setItem("flyscout.theme", "dark")
    expect(getStoredTheme()).toBe("dark")
  })
  it("ignores garbage in storage", () => {
    localStorage.setItem("flyscout.theme", "purple")
    expect(getStoredTheme()).toBe("light")
  })
  it("still works when storage is unavailable (private browsing)", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied")
    })
    expect(getStoredTheme()).toBe("light")
    vi.restoreAllMocks()
  })
})

describe("applyTheme", () => {
  it("toggles the dark class and remembers the choice", () => {
    applyTheme("dark")
    expect(document.documentElement).toHaveClass("dark")
    expect(localStorage.getItem("flyscout.theme")).toBe("dark")
    applyTheme("light")
    expect(document.documentElement).not.toHaveClass("dark")
    expect(localStorage.getItem("flyscout.theme")).toBe("light")
  })
  it("still switches the page when it can't persist the choice", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota")
    })
    expect(() => applyTheme("dark")).not.toThrow()
    expect(document.documentElement).toHaveClass("dark")
    vi.restoreAllMocks()
  })
})
