import { useState } from "react"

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
        className="h-6 w-6 shrink-0 rounded-full bg-white object-contain ring-1 ring-slate-200 dark:ring-slate-700"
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
}

export function FlightCard({ flight, variant = "bookable" }: FlightCardProps) {
  const isSummary = variant === "outbound-summary"
  const hasLink = Boolean(flight.booking_url)
  const ctaClassName =
    "rounded-lg bg-slate-900 px-4 py-2 text-white hover:bg-slate-800 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"

  const departureDate = datePart(flight.departure_time)
  const arrivalDate = datePart(flight.arrival_time)
  // Only show the arrival date too when it actually differs from departure
  // (overnight/red-eye legs) - a same-day flight just needs the one date.
  const spansMultipleDays = Boolean(departureDate && arrivalDate && departureDate !== arrivalDate)

  return (
    <div
      className={`flex flex-col gap-4 rounded-2xl border p-5 shadow-sm transition sm:flex-row sm:items-center sm:justify-between ${
        isSummary
          ? "border-dashed border-slate-300 bg-slate-50 dark:border-slate-700 dark:bg-slate-950"
          : "border-slate-200 bg-white hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:shadow-none"
      }`}
    >
      {/* Airline identity */}
      <div className="flex items-center gap-2 sm:w-40 sm:shrink-0">
        <AirlineBadge airline={flight.airline} logoUrl={flight.airline_logo} />
        <div>
          {isSummary && (
            <div className="mb-0.5 text-[10px] font-semibold tracking-wide text-slate-400 uppercase dark:text-slate-500">
              Outbound
            </div>
          )}
          <div className="text-sm font-semibold text-slate-900 dark:text-white">
            {flight.airline ?? "Unknown airline"}
          </div>
          {flight.flight_number && (
            <div className="text-xs text-slate-500 dark:text-slate-400">{flight.flight_number}</div>
          )}
          {departureDate && (
            <div className="text-xs text-slate-400 dark:text-slate-500">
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
          <div className="text-lg font-bold tabular-nums text-slate-900 dark:text-white">
            {formatTime(flight.departure_time)}
          </div>
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
            {flight.departure_code ?? "—"}
          </div>
        </div>

        <div className="flex flex-col items-center gap-1 text-slate-400 dark:text-slate-500">
          <div className="text-xs">{formatDuration(flight.duration_minutes)}</div>
          <div className="h-px w-16 bg-slate-300 sm:w-24 dark:bg-slate-700" />
          <div className="text-xs">{stopsLabel(flight.stops)}</div>
        </div>

        <div className="text-center">
          <div className="text-lg font-bold tabular-nums text-slate-900 dark:text-white">
            {formatTime(flight.arrival_time)}
          </div>
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
            {flight.arrival_code ?? "—"}
          </div>
        </div>
      </div>

      {/* Pricing + CTA - the outbound summary isn't independently priced or
          bookable, so it gets a plain note here instead. */}
      <div className="flex items-center justify-between gap-4 sm:w-40 sm:flex-col sm:items-end sm:justify-center sm:gap-1">
        {isSummary ? (
          <div className="text-xs text-slate-400 italic dark:text-slate-500">Priced with return below</div>
        ) : (
          <>
            <div className="text-right">
              <div className="text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                {formatPrice(flight.price, flight.currency)}
              </div>
              <div className="text-xs text-slate-500 dark:text-slate-400">per person</div>
              <div className="text-[10px] text-slate-400 dark:text-slate-500">Confirm on airline site</div>
            </div>
            {hasLink ? (
              <a
                href={flight.booking_url!}
                target="_blank"
                rel="noopener noreferrer"
                className={buttonVariants({ className: ctaClassName })}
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
  )
}
