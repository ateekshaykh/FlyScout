import { screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { Route, Routes } from "react-router-dom"
import { describe, expect, it } from "vitest"

import { BrandLogo } from "@/components/BrandLogo"
import { authValue, renderApp } from "@/test/utils"

import Landing from "./Landing"
import NotFound from "./NotFound"

describe("Landing", () => {
  const mount = () =>
    renderApp(
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/register" element={<div>register page</div>} />
        <Route path="/login" element={<div>login page</div>} />
      </Routes>,
      { auth: authValue({ user: null }) },
    )

  it("pitches the product and sets the tab title", () => {
    mount()
    expect(document.title).toBe("FlyScout - Find, compare, fly cheaper")
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("FlyScout finds and filters flight options according to your needs.")
    expect(screen.getByText("Three steps between \"where to?\" and a booked seat.")).toBeInTheDocument()
  })

  it("lists every step and capability", () => {
    mount()
    for (const title of [
      "Ask naturally",
      "Compare real fares",
      "Book with the real seller",
      "Every seller, compared",
      "Round trips, priced honestly",
      "Preferences that stick",
    ]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument()
    }
  })

  it("includes the animated chat demo, with a plain-text summary for screen readers", () => {
    mount()
    expect(screen.getByText(/Example conversation\./)).toHaveClass("sr-only")
  })

  it("makes the privacy promise plainly", () => {
    mount()
    expect(screen.getByText(/never touches your payment/i)).toBeInTheDocument()
  })

  it("Sign up and Sign in lead to the right pages", async () => {
    mount()
    const user = userEvent.setup()
    expect(screen.getByRole("link", { name: /sign up/i })).toHaveAttribute("href", "/register")
    expect(screen.getByRole("link", { name: /sign in/i })).toHaveAttribute("href", "/login")
    await user.click(screen.getByRole("link", { name: /sign up/i }))
    expect(await screen.findByText("register page")).toBeInTheDocument()
  })

  it("has a footer crediting the data source", () => {
    mount()
    expect(screen.getByText(/Flight data via Google Flights \(SerpAPI\)/)).toBeInTheDocument()
  })
})

describe("NotFound", () => {
  it("explains and links home", async () => {
    renderApp(
      <Routes>
        <Route path="/" element={<div>home</div>} />
        <Route path="*" element={<NotFound />} />
      </Routes>,
      { route: "/nope" },
    )
    expect(document.title).toBe("Page not found - FlyScout")
    expect(screen.getByText("404")).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole("link", { name: /back to flyscout/i }))
    expect(await screen.findByText("home")).toBeInTheDocument()
  })
})

describe("BrandLogo", () => {
  it("shows the wordmark, with the tagline only when asked", () => {
    const { rerender } = renderApp(<BrandLogo />)
    expect(screen.getByText("FlyScout")).toBeInTheDocument()
    expect(screen.queryByText("Find, compare, fly cheaper.")).not.toBeInTheDocument()
    rerender(<BrandLogo withTagline />)
    expect(screen.getByText("Find, compare, fly cheaper.")).toBeInTheDocument()
  })

  it("has a compact size for headers", () => {
    const { container } = renderApp(<BrandLogo size="sm" />)
    expect(container.querySelector(".h-10.w-10")).toBeInTheDocument()
    expect(container.querySelector(".h-14.w-14")).not.toBeInTheDocument()
  })
})
