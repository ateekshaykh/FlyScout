import { describe, expect, it } from "vitest"

import {
  airlineDotColor,
  datePart,
  deriveRoute,
  findCheapestIndex,
  findFastestIndex,
  formatDateWithDay,
  formatDuration,
  formatPrice,
  formatTime,
  stopsLabel,
  type FlightCardData,
} from "./flights"

function card(overrides: Partial<FlightCardData> = {}): FlightCardData {
  return {
    index: 1,
    airline: "IndiGo",
    airline_logo: null,
    flight_number: "6E 204",
    departure_code: "BOM",
    departure_time: "2026-09-04 06:15",
    arrival_code: "DEL",
    arrival_time: "2026-09-04 08:25",
    duration_minutes: 130,
    stops: 0,
    price: 5000,
    currency: "INR",
    booking_url: null,
    book_with: null,
    ...overrides,
  }
}

describe("formatPrice", () => {
  it("uses the currency symbol, or the code for unknown currencies", () => {
    expect(formatPrice(9850, "INR")).toBe("₹9850")
    expect(formatPrice(120, "usd")).toBe("$120")
    expect(formatPrice(99, "CHF")).toBe("CHF 99")
  })
  it("defaults to rupees when no currency is given, and shows a dash with no price", () => {
    expect(formatPrice(500, null)).toBe("₹500")
    expect(formatPrice(null, "INR")).toBe("—")
  })
})

describe("time and date helpers", () => {
  it("formatTime takes the clock part of SerpAPI's timestamp", () => {
    expect(formatTime("2026-09-04 12:15")).toBe("12:15")
    expect(formatTime("  2026-09-04 07:05 ")).toBe("07:05")
    expect(formatTime(null)).toBe("--:--")
  })
  it("datePart takes the date part", () => {
    expect(datePart("2026-09-04 12:15")).toBe("2026-09-04")
    expect(datePart(null)).toBeNull()
    expect(datePart("")).toBeNull()
  })
  it("formatDateWithDay reads a bare date as LOCAL time (no timezone roll-back)", () => {
    // Sep 4, 2026 is a Friday; a UTC parse would show Sep 3 in zones behind UTC.
    const out = formatDateWithDay("2026-09-04")
    expect(out).toContain("4")
    expect(out).toMatch(/Sep/)
    expect(out).toMatch(/Fri/)
    expect(formatDateWithDay("nonsense")).toBeNull()
    expect(formatDateWithDay("2026-09")).toBeNull()
    expect(formatDateWithDay(null)).toBeNull()
  })
  it("formatDuration and stopsLabel", () => {
    expect(formatDuration(130)).toBe("2h 10m")
    expect(formatDuration(45)).toBe("45m")
    expect(formatDuration(120)).toBe("2h 0m")
    expect(formatDuration(null)).toBe("—")
    expect(formatDuration(0)).toBe("—")
    expect(stopsLabel(0)).toBe("Non-stop")
    expect(stopsLabel(1)).toBe("1 stop")
    expect(stopsLabel(2)).toBe("2 stops")
  })
})

describe("deriveRoute", () => {
  it("one-way: the route is read from the first flight", () => {
    expect(deriveRoute([card(), card({ index: 2 })], null)).toEqual({ origin: "BOM", destination: "DEL", count: 2, isRoundTrip: false })
  })
  it("round trip: the route comes from the outbound card, since returns run backwards", () => {
    const returns = [card({ departure_code: "DEL", arrival_code: "BOM" })]
    expect(deriveRoute(returns, card())).toEqual({ origin: "BOM", destination: "DEL", count: 1, isRoundTrip: true })
  })
  it("is null when there is nothing to derive it from", () => {
    expect(deriveRoute([], null)).toBeNull()
    expect(deriveRoute([card({ departure_code: null })], null)).toBeNull()
  })
})

describe("badges", () => {
  it("findCheapestIndex picks the lowest price and ignores unpriced flights", () => {
    expect(findCheapestIndex([card({ price: 300 }), card({ price: 100 }), card({ price: null }), card({ price: 200 })])).toBe(1)
    expect(findCheapestIndex([card({ price: null })])).toBeNull()
    expect(findCheapestIndex([])).toBeNull()
  })
  it("a price tie goes to the faster flight", () => {
    const flights = [card({ price: 100, duration_minutes: 200 }), card({ price: 100, duration_minutes: 150 }), card({ price: 100, duration_minutes: 180 })]
    expect(findCheapestIndex(flights)).toBe(1)
    expect(findCheapestIndex([card({ price: 100, duration_minutes: null }), card({ price: 100, duration_minutes: 90 })])).toBe(1)
  })
  it("findFastestIndex picks the shortest duration; a tie goes to the cheaper flight", () => {
    expect(findFastestIndex([card({ duration_minutes: 200 }), card({ duration_minutes: 90 }), card({ duration_minutes: null })])).toBe(1)
    expect(findFastestIndex([card({ duration_minutes: 100, price: 500 }), card({ duration_minutes: 100, price: 300 })])).toBe(1)
    expect(findFastestIndex([card({ duration_minutes: null })])).toBeNull()
  })
})

describe("airlineDotColor", () => {
  it("is stable per airline and falls back for unknown ones", () => {
    expect(airlineDotColor("IndiGo")).toBe(airlineDotColor("IndiGo"))
    expect(airlineDotColor("IndiGo")).toMatch(/^bg-/)
    expect(airlineDotColor(null)).toBe("bg-muted-foreground")
  })
})
