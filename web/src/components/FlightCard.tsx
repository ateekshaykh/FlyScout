import { useState } from "react"
import { TrendingDown, Zap } from "lucide-react"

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
  /** "outbound-summary" is the auto-picked round-trip outbound leg - shown
   * for context only, not independently priced or bookable (the paired
   * return card's price already covers the full round trip). */
  variant?: "bookable" | "outbound-summary"
  /** Badges - is this the cheapest / fastest option among the results it was
   * returned alongside? Uses the same icons as the matching prompt chips. */
  isCheapest?: boolean
  isFastest?: boolean
}

export function FlightCard({ flight, variant = "bookable", isCheapest = false, isFastest = false }: FlightCardProps) {
  const isSummary = variant === "outbound-summary"
  const hasLink = Boolean(flight.booking_url)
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
        isSummary ? "border-dashed border-border bg-muted" : "border-border bg-card hover:shadow-md dark:hover:shadow-none"
      }`}
    >
      {(isCheapest || isFastest) && (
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
        </div>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {/* Airline identity */}
        <div className="flex items-center gap-2 sm:w-40 sm:shrink-0">
          <AirlineBadge airline={flight.airline} logoUrl={flight.airline_logo} />
          <div>
            {isSummary && (
              <div className="mb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                Outbound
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

        {/* Pricing + CTA - the outbound summary isn't independently priced or
            bookable, so it gets a plain note here instead. */}
        <div className="flex items-center justify-between gap-4 sm:w-40 sm:flex-col sm:items-end sm:justify-center sm:gap-1">
          {isSummary ? (
            <div className="text-xs text-muted-foreground italic">Priced with return below</div>
          ) : (
            <>
              <div className="text-right">
                <div className="text-lg font-bold tabular-nums text-foreground">
                  {formatPrice(flight.price, flight.currency)}
                </div>
                <div className="text-xs text-muted-foreground">per person</div>
                <div className="text-[10px] text-muted-foreground">Confirm on airline site</div>
              </div>
              {hasLink ? (
                <a
                  href={flight.booking_url!}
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
