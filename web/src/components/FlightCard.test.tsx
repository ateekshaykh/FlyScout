import { fireEvent, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import type { FlightCardData } from "@/lib/flights"

import { FlightCard } from "./FlightCard"

function flight(overrides: Partial<FlightCardData> = {}): FlightCardData {
  return {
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
    ...overrides,
  }
}

describe("a bookable card", () => {
  it("shows who, when, how long, how many stops and the price", () => {
    render(<FlightCard flight={flight()} />)
    expect(screen.getByText("IndiGo")).toBeInTheDocument()
    expect(screen.getByText("6E 611")).toBeInTheDocument()
    expect(screen.getByText("18:30")).toBeInTheDocument()
    expect(screen.getByText("20:45")).toBeInTheDocument()
    expect(screen.getByText("DEL")).toBeInTheDocument()
    expect(screen.getByText("BOM")).toBeInTheDocument()
    expect(screen.getByText("2h 15m")).toBeInTheDocument()
    expect(screen.getByText("Non-stop")).toBeInTheDocument()
    expect(screen.getByText("₹9850")).toBeInTheDocument()
    expect(screen.getByText("per person")).toBeInTheDocument()
    expect(screen.getByText("Confirm on airline site")).toBeInTheDocument()
  })

  it("Select is a link to the seller's own booking page, opening safely in a new tab", () => {
    render(<FlightCard flight={flight()} />)
    const link = screen.getByRole("link", { name: "Select" })
    expect(link).toHaveAttribute("href", "https://www.goindigo.in/book?x=1")
    expect(link).toHaveAttribute("target", "_blank")
    expect(link).toHaveAttribute("rel", "noopener noreferrer")
  })

  it("says Unavailable (and offers no link) when no booking link could be resolved", () => {
    render(<FlightCard flight={flight({ booking_url: null })} />)
    expect(screen.queryByRole("link")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Unavailable" })).toBeDisabled()
  })

  it("labels a round-trip price as the whole trip", () => {
    render(<FlightCard flight={flight()} roundTrip />)
    expect(screen.getByText("round trip total, per person")).toBeInTheDocument()
  })

  it("shows a dash instead of a price when there isn't one", () => {
    render(<FlightCard flight={flight({ price: null })} />)
    expect(screen.getByText("—")).toBeInTheDocument()
  })

  it("shows the stops count", () => {
    render(<FlightCard flight={flight({ stops: 2 })} />)
    expect(screen.getByText("2 stops")).toBeInTheDocument()
  })

  it("shows both dates when the flight lands on a different day", () => {
    render(<FlightCard flight={flight({ departure_time: "2026-09-04 23:30", arrival_time: "2026-09-05 02:10" })} />)
    expect(screen.getByText(/→ .*5/)).toBeInTheDocument() // the arrival date line
  })

  it("copes with missing data without breaking the layout", () => {
    render(
      <FlightCard flight={flight({ airline: null, flight_number: null, departure_time: null, arrival_time: null, departure_code: null, arrival_code: null, duration_minutes: null })} />,
    )
    expect(screen.getByText("Unknown airline")).toBeInTheDocument()
    expect(screen.getAllByText("--:--")).toHaveLength(2)
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3) // codes + duration
  })
})

describe("badges and comparing sellers", () => {
  it("shows Cheapest and Fastest when asked, and neither by default", () => {
    const { rerender } = render(<FlightCard flight={flight()} />)
    expect(screen.queryByText("Cheapest")).not.toBeInTheDocument()
    expect(screen.queryByText("Fastest")).not.toBeInTheDocument()
    rerender(<FlightCard flight={flight()} isCheapest isFastest />)
    expect(screen.getByText("Cheapest")).toBeInTheDocument()
    expect(screen.getByText("Fastest")).toBeInTheDocument()
  })

  it("Compare sellers only exists when a handler is given, and calls it", async () => {
    const { rerender } = render(<FlightCard flight={flight()} />)
    expect(screen.queryByRole("button", { name: /compare sellers/i })).not.toBeInTheDocument()
    const onShowResellers = vi.fn()
    rerender(<FlightCard flight={flight()} onShowResellers={onShowResellers} />)
    await userEvent.setup().click(screen.getByRole("button", { name: /compare sellers/i }))
    expect(onShowResellers).toHaveBeenCalledTimes(1)
  })
})

describe("the airline logo", () => {
  it("shows the real logo when there is one", () => {
    render(<FlightCard flight={flight({ airline_logo: "https://www.gstatic.com/flights/airline_logos/70px/6E.png" })} />)
    const logo = screen.getByRole("img", { name: "IndiGo" })
    expect(logo).toHaveAttribute("src", "https://www.gstatic.com/flights/airline_logos/70px/6E.png")
  })

  it("falls back to a coloured dot if the image fails to load", () => {
    const { container } = render(<FlightCard flight={flight({ airline_logo: "https://broken.example/logo.png" })} />)
    fireEvent.error(screen.getByRole("img", { name: "IndiGo" }))
    expect(screen.queryByRole("img")).not.toBeInTheDocument()
    expect(container.querySelector("span.rounded-full[aria-hidden='true']")).toBeInTheDocument()
  })

  it("uses a generic alt text when the airline is unknown", () => {
    render(<FlightCard flight={flight({ airline: null, airline_logo: "https://x/y.png" })} />)
    expect(screen.getByRole("img", { name: "Airline logo" })).toBeInTheDocument()
  })
})

describe("the round-trip outbound summary", () => {
  it("is labelled Outbound, prices 'from' the cheapest return, and cannot be booked", () => {
    render(<FlightCard flight={flight({ price: 2400, booking_url: null })} variant="outbound-summary" />)
    expect(screen.getByText("Outbound")).toBeInTheDocument()
    expect(screen.getByText("From ₹2400")).toBeInTheDocument()
    expect(screen.getByText("round trip total, per person")).toBeInTheDocument()
    expect(screen.queryByRole("link")).not.toBeInTheDocument()
    expect(screen.queryByRole("button")).not.toBeInTheDocument()
  })

  it("shows a dash when no return is priced yet", () => {
    render(<FlightCard flight={flight({ price: null })} variant="outbound-summary" />)
    expect(screen.getByText("—")).toBeInTheDocument()
  })
})

describe("an outbound option awaiting the user's pick", () => {
  it("offers Select (a button, not a link) and says it's priced with the return", async () => {
    const onSelect = vi.fn()
    render(<FlightCard flight={flight()} variant="outbound-option" onSelect={onSelect} />)
    expect(screen.getByText("Outbound option")).toBeInTheDocument()
    expect(screen.getByText("Priced with your return")).toBeInTheDocument()
    expect(screen.queryByRole("link")).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole("button", { name: "Select" }))
    expect(onSelect).toHaveBeenCalledTimes(1)
  })

  it("can be disabled once a sibling has been picked", async () => {
    const onSelect = vi.fn()
    render(<FlightCard flight={flight()} variant="outbound-option" onSelect={onSelect} disabled />)
    const select = screen.getByRole("button", { name: "Select" })
    expect(select).toBeDisabled()
    await userEvent.setup().click(select)
    expect(onSelect).not.toHaveBeenCalled()
  })
})

describe("link safety", () => {
  it.each(["javascript:alert(document.cookie)", "data:text/html,<script>alert(1)</script>", "//evil.example/x", "/relative", "JaVaScRiPt:alert(1)"])(
    "never links to %s - the card shows Unavailable instead",
    (hostile) => {
      render(<FlightCard flight={flight({ booking_url: hostile })} />)
      expect(screen.queryByRole("link")).not.toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Unavailable" })).toBeDisabled()
    },
  )

  it("links to the normalized URL when it is safe", () => {
    render(<FlightCard flight={flight({ booking_url: "  HTTPS://Vendor.Example/book?a=1  " })} />)
    expect(screen.getByRole("link", { name: "Select" })).toHaveAttribute("href", "https://vendor.example/book?a=1")
  })
})
