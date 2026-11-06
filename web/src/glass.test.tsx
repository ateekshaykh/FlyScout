import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import { AuthLayout } from "@/components/AuthLayout"
import { EditProfileDialog } from "@/components/EditProfileDialog"
import { FlightCard } from "@/components/FlightCard"
import { Sidebar } from "@/components/Sidebar"
import { VerifyEmailBanner } from "@/components/VerifyEmailBanner"
import { authValue, renderApp } from "@/test/utils"

// The stylesheet half of the glass contract is web/tests/glass-css.test.ts. This
// half pins that the surfaces meant to be glass still carry the classes.

describe("the surfaces that are meant to be glass", () => {
  const OPAQUE = /(^|\s)bg-(card|background|popover)(\s|$)/

  function expectGlass(el: Element | null, kind: "glass" | "glass-strong" | "glass-bar") {
    expect(el, `expected a ${kind} element`).not.toBeNull()
    expect(el!.classList.contains(kind), `${kind} on <${el!.tagName.toLowerCase()} class="${el!.className}">`).toBe(true)
    expect(el!.className).not.toMatch(OPAQUE) // not quietly opaque again
  }

  it("the auth card", () => {
    const { container } = render(<AuthLayout>hello</AuthLayout>)
    expectGlass(screen.getByText("hello"), "glass-strong")
    expect(container.firstElementChild!.className).not.toMatch(OPAQUE) // and the page lets the backdrop show through
  })

  it("a dialog", async () => {
    renderApp(<EditProfileDialog open onOpenChange={vi.fn()} />)
    expectGlass(await screen.findByRole("dialog"), "glass-strong")
  })

  it("the sidebar", async () => {
    vi.spyOn(await import("@/lib/api"), "listChats").mockResolvedValue([])
    const { container } = renderApp(
      <Sidebar onNewChat={vi.fn()} onSelectChat={vi.fn()} activeChatId={null} chatsVersion={0} />,
    )
    expectGlass(container.querySelector("aside"), "glass-bar")
  })

  it("the verify-email banner", () => {
    renderApp(<VerifyEmailBanner />, { auth: authValue() })
    expectGlass(screen.getByRole("status"), "glass-bar")
  })

  it("a flight card", () => {
    const { container } = render(
      <FlightCard
        flight={{
          index: 1,
          airline: "IndiGo",
          airline_logo: null,
          flight_number: "6E 611",
          departure_code: "DEL",
          departure_time: "2026-09-04 18:30",
          arrival_code: "BOM",
          arrival_time: "2026-09-04 20:45",
          duration_minutes: 135,
          stops: 0,
          price: 9850,
          currency: "INR",
          booking_url: "https://www.goindigo.in/book?x=1",
          book_with: "IndiGo",
        }}
      />,
    )
    expectGlass(container.firstElementChild, "glass")
  })
})
