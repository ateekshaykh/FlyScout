import { useState } from "react"
import { Tags, TrendingDown, Zap } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  airlineDotColor,
  datePart,
  formatDateWithDay,
  formatDuration,
  formatPrice,
  formatTime,
  stopsLabel,
  type FlightCardData,
} from "@/lib/flights"
import { safeExternalUrl } from "@/lib/safeUrl"
import { cn } from "@/lib/utils"

/** Real airline logo (from Google's own CDN, via SerpAPI) when we have one
 * and it loads; falls back to the plain colored dot otherwise - missing
 * data or a broken image should never break the card layout. */
function AirlineBadge({ airline, logoUrl }: { airline: string | null; logoUrl: string | null }) {
  const [failed, setFailed] = useState(false)

  if (logoUrl && !failed) {
    return (
      <img
        src={logoUrl}
        alt={airline ?? "Airline logo"}
        className="h-6 w-auto shrink-0"
        onError={() => setFailed(true)}
      />
    )
  }

  return <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${airlineDotColor(airline)}`} aria-hidden="true" />
}

interface FlightCardProps {
  flight: FlightCardData
  /** "outbound-summary" is the round-trip outbound leg the user already
   * picked - shown for context only, not independently priced or bookable
   * (the paired return card's price already covers the full round trip).
   * "outbound-option" is one of several CANDIDATE outbound legs awaiting a
   * pick (see onSelect) - same "not independently priced yet" styling, but
   * with a Select button instead of just a note. */
  variant?: "bookable" | "outbound-summary" | "outbound-option"
  /** Badges - is this the cheapest / fastest option among the results it was
   * returned alongside? Uses the same icons as the matching prompt chips. */
  isCheapest?: boolean
  isFastest?: boolean
  /** variant "outbound-option" only - called when the user picks this one. */
  onSelect?: () => void
  /** variant "outbound-option" only - true once a sibling option in the same
   * group has already been picked, so a double-click can't fire two searches. */
  disabled?: boolean
  /** True when `flight.price` is a ROUND-TRIP total (both legs), not a
   * single-leg fare - changes the price area's wording so it's never
   * mistaken for a one-way price. Google Flights never splits a round
   * trip's fare per leg (see backend/flight_search.py), so this is about
   * labeling the one real total honestly, not showing two separate prices. */
  roundTrip?: boolean
  /** Opens a list of the OTHER sellers (OTAs, the airline itself) offering
   * this exact flight, cheapest first - available on every bookable card,
   * not just the one marked cheapest, since each flight has its own
   * independent set of sellers (see backend/flight_search.py's module
   * docstring). Omitted entirely for "outbound-summary"/"outbound-option"
   * cards - those aren't independently bookable yet, so there's no
   * per-seller data to show. */
  onShowResellers?: () => void
}

export function FlightCard({
  flight,
  variant = "bookable",
  isCheapest = false,
  isFastest = false,
  onSelect,
  disabled = false,
  roundTrip = false,
  onShowResellers,
}: FlightCardProps) {
  // Both share the dashed/muted "not independently priced or bookable yet"
  // styling - they differ only in the CTA area below (a plain note vs a
  // Select button).
  const isNotBookable = variant === "outbound-summary" || variant === "outbound-option"
  // Only a real http(s) URL ever becomes a link - see lib/safeUrl.ts. Anything
  // else (a hostile or malformed value) is treated like "no link available".
  const bookingUrl = safeExternalUrl(flight.booking_url)
  const hasLink = bookingUrl !== null
  // No color classes here - the default Button/buttonVariants() variant
  // already carries the gradient CTA styling; this just sets shape/spacing.
  const ctaClassName = "rounded-lg px-4 py-2"

  const departureDate = datePart(flight.departure_time)
  const arrivalDate = datePart(flight.arrival_time)
  // Only show the arrival date too when it actually differs from departure
  // (overnight/red-eye legs) - a same-day flight just needs the one date.
  const spansMultipleDays = Boolean(departureDate && arrivalDate && departureDate !== arrivalDate)

  return (
    <div
      className={`flex flex-col gap-3 rounded-2xl border p-5 shadow-sm transition ${
        isNotBookable ? "border-dashed border-border bg-muted" : "border-border bg-card hover:shadow-md dark:hover:shadow-none"
      }`}
    >
      {(isCheapest || isFastest || onShowResellers) && (
        <div className="flex flex-wrap items-center gap-2">
          {isCheapest && (
            <Badge
              variant="outline"
              className="gap-1 border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
            >
              <TrendingDown className="h-3 w-3" />
              Cheapest
            </Badge>
          )}
          {isFastest && (
            <Badge
              variant="outline"
              className="gap-1 border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400"
            >
              <Zap className="h-3 w-3" />
              Fastest
            </Badge>
          )}
          {/* Every bookable card gets this, not just the cheapest one - each
              flight has its own independent set of sellers (see
              backend/flight_search.py's module docstring) worth comparing. */}
          {onShowResellers && (
            <button
              type="button"
              onClick={onShowResellers}
              className="ml-auto flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground outline-none transition hover:border-primary/50 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              <Tags className="h-3 w-3" />
              Compare sellers
            </button>
          )}
        </div>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {/* Airline identity */}
        <div className="flex items-center gap-2 sm:w-40 sm:shrink-0">
          <AirlineBadge airline={flight.airline} logoUrl={flight.airline_logo} />
          <div>
            {isNotBookable && (
              <div className="mb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                {variant === "outbound-option" ? "Outbound option" : "Outbound"}
              </div>
            )}
            <div className="text-sm font-semibold text-foreground">{flight.airline ?? "Unknown airline"}</div>
            {flight.flight_number && <div className="text-xs text-muted-foreground">{flight.flight_number}</div>}
            {departureDate && (
              <div className="text-xs text-muted-foreground">
                {spansMultipleDays ? (
                  <>
                    <div>{formatDateWithDay(departureDate)}</div>
                    <div>→ {formatDateWithDay(arrivalDate)}</div>
                  </>
                ) : (
                  formatDateWithDay(departureDate)
                )}
              </div>
            )}
          </div>
        </div>

        {/* Departure / arrival block */}
        <div className="flex flex-1 items-center justify-center gap-4 sm:gap-8">
          <div className="text-center">
            <div className="text-lg font-bold tabular-nums text-foreground">{formatTime(flight.departure_time)}</div>
            <div className="text-xs font-medium text-muted-foreground">{flight.departure_code ?? "—"}</div>
          </div>

          <div className="flex flex-col items-center gap-1 text-muted-foreground">
            <div className="text-xs">{formatDuration(flight.duration_minutes)}</div>
            <div className="bg-border h-px w-16 sm:w-24" />
            <div className="text-xs">{stopsLabel(flight.stops)}</div>
          </div>

          <div className="text-center">
            <div className="text-lg font-bold tabular-nums text-foreground">{formatTime(flight.arrival_time)}</div>
            <div className="text-xs font-medium text-muted-foreground">{flight.arrival_code ?? "—"}</div>
          </div>
        </div>

        {/* Pricing + CTA. "outbound-option" has no price yet at all (see its
            note below) - Google doesn't price a lone leg, and which return
            it'll be paired with isn't chosen yet either. "outbound-summary"
            DOES have a real price once shown (the cheapest of the return
            options below, computed server-side - see build_outbound_card) -
            rendered like a bookable price, just without a CTA (this leg
            alone was never independently bookable to begin with). */}
        <div className="flex items-center justify-between gap-4 sm:w-40 sm:flex-col sm:items-end sm:justify-center sm:gap-1">
          {variant === "outbound-option" ? (
            <>
              <div className="text-xs text-muted-foreground italic">Priced with your return</div>
              <Button onClick={onSelect} disabled={disabled} className={ctaClassName}>
                Select
              </Button>
            </>
          ) : variant === "outbound-summary" ? (
            <div className="text-right">
              <div className="text-lg font-bold tabular-nums text-foreground">
                {flight.price != null ? `From ${formatPrice(flight.price, flight.currency)}` : "—"}
              </div>
              <div className="text-xs text-muted-foreground">round trip total, per person</div>
            </div>
          ) : (
            <>
              <div className="text-right">
                <div className="text-lg font-bold tabular-nums text-foreground">
                  {formatPrice(flight.price, flight.currency)}
                </div>
                <div className="text-xs text-muted-foreground">{roundTrip ? "round trip total, per person" : "per person"}</div>
                <div className="text-[10px] text-muted-foreground">Confirm on airline site</div>
              </div>
              {hasLink ? (
                <a
                  href={bookingUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={cn(buttonVariants({ className: ctaClassName }))}
                >
                  Select
                </a>
              ) : (
                <Button disabled className={ctaClassName}>
                  Unavailable
                </Button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
