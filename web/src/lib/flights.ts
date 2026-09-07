export interface FlightCardData {
  index: number
  airline: string | null
  airline_logo: string | null
  flight_number: string | null
  departure_code: string | null
  departure_time: string | null
  arrival_code: string | null
  arrival_time: string | null
  duration_minutes: number | null
  stops: number
  price: number | null
  currency: string | null
  booking_url: string | null
  book_with: string | null
}

const CURRENCY_SYMBOLS: Record<string, string> = { INR: "₹", USD: "$", EUR: "€", GBP: "£", JPY: "¥" }

export function formatPrice(price: number | null, currency: string | null): string {
  if (price == null) return "—"
  const symbol = currency ? (CURRENCY_SYMBOLS[currency.toUpperCase()] ?? currency.toUpperCase() + " ") : "₹"
  return `${symbol}${price}`
}

/** "2026-09-04 12:15" (SerpAPI's format) -> "12:15". Falls back to whatever's after the last space. */
export function formatTime(value: string | null): string {
  if (!value) return "--:--"
  const parts = value.trim().split(" ")
  return parts[parts.length - 1] ?? value
}

/** "2026-09-04 12:15" -> "2026-09-04" (just the date portion, for same/different-day comparisons). */
export function datePart(value: string | null): string | null {
  if (!value) return null
  return value.trim().split(" ")[0] || null
}

/** "2026-09-04" -> "Sep 4, Fri". Parsed as a LOCAL date (not UTC) - a bare
 * "YYYY-MM-DD" is otherwise interpreted as UTC midnight by Date, which can
 * roll back to the previous day once formatted in a timezone behind UTC. */
export function formatDateWithDay(value: string | null): string | null {
  const ymd = value?.split("-").map(Number)
  if (!ymd || ymd.length !== 3 || ymd.some((n) => Number.isNaN(n))) return null
  const [year, month, day] = ymd
  const date = new Date(year, month - 1, day)
  const weekday = date.toLocaleDateString(undefined, { weekday: "short" })
  const monthDay = date.toLocaleDateString(undefined, { month: "short", day: "numeric" })
  return `${monthDay}, ${weekday}`
}

export function formatDuration(minutes: number | null): string {
  if (!minutes) return "—"
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

export function stopsLabel(stops: number): string {
  return stops === 0 ? "Non-stop" : `${stops} stop${stops > 1 ? "s" : ""}`
}

export interface RouteInfo {
  origin: string
  destination: string
  count: number
  isRoundTrip: boolean
}

/** For a one-way search, any card's departure_code/arrival_code gives the
 * route directly. For a round trip, `flights` holds the RETURN options -
 * their departure/arrival are backwards relative to the overall trip - so
 * the route has to come from the outbound summary card instead, when one
 * is present. `count` is always how many bookable options came back. */
export function deriveRoute(flights: FlightCardData[], outbound: FlightCardData | null): RouteInfo | null {
  if (outbound?.departure_code && outbound.arrival_code) {
    return { origin: outbound.departure_code, destination: outbound.arrival_code, count: flights.length, isRoundTrip: true }
  }
  const first = flights[0]
  if (!first || !first.departure_code || !first.arrival_code) return null
  return { origin: first.departure_code, destination: first.arrival_code, count: flights.length, isRoundTrip: false }
}

// Deterministic color per airline, matching "discrete colored dot" in the spec.
const DOT_COLORS = ["bg-orange-500", "bg-red-500", "bg-purple-500", "bg-blue-500", "bg-emerald-500", "bg-amber-500"]

export function airlineDotColor(airline: string | null): string {
  if (!airline) return "bg-muted-foreground"
  let hash = 0
  for (let i = 0; i < airline.length; i++) hash = (hash * 31 + airline.charCodeAt(i)) >>> 0
  return DOT_COLORS[hash % DOT_COLORS.length]
}
