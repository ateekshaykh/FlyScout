import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it } from "vitest"

import { ThemeToggle } from "./ThemeToggle"

beforeEach(() => {
  localStorage.clear()
  document.documentElement.classList.remove("dark")
})

describe("ThemeToggle", () => {
  it("offers the mode you'd switch TO", () => {
    render(<ThemeToggle />)
    expect(screen.getByRole("button", { name: "Switch to dark theme" })).toBeInTheDocument()
  })

  it("starts from the stored theme", () => {
    localStorage.setItem("flyscout.theme", "dark")
    render(<ThemeToggle />)
    expect(screen.getByRole("button", { name: "Switch to light theme" })).toBeInTheDocument()
  })

  it("toggles the page, the stored choice and its own label", async () => {
    render(<ThemeToggle className="fixed top-4" />)
    const user = userEvent.setup()
    await user.click(screen.getByRole("button"))
    expect(document.documentElement).toHaveClass("dark")
    expect(localStorage.getItem("flyscout.theme")).toBe("dark")
    expect(screen.getByRole("button", { name: "Switch to light theme" })).toHaveClass("fixed")
    await user.click(screen.getByRole("button"))
    expect(document.documentElement).not.toHaveClass("dark")
  })
})
