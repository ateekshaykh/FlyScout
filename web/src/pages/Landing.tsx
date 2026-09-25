import { Link } from "react-router-dom"
import { ArrowRight, MessageCircle, Repeat, ShieldCheck, SlidersHorizontal, Sparkles, Tags, TrendingDown, Zap } from "lucide-react"

import { BrandLogo } from "@/components/BrandLogo"
import { ThemeToggle } from "@/components/ThemeToggle"
import { Badge } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"
import { useDocumentTitle } from "@/lib/useDocumentTitle"
import { cn } from "@/lib/utils"

const FEATURES = [
  {
    icon: MessageCircle,
    title: "Ask naturally",
    description: "Tell FlyScout where and when in plain language - no dropdowns or filters to configure.",
  },
  {
    icon: TrendingDown,
    title: "Compare real fares",
    description: "Live results from Google Flights, ranked so the best options surface first.",
  },
  {
    icon: ShieldCheck,
    title: "Book with the real seller",
    description:
      "Click through to that seller's own site to finish - the airline itself, or whichever real option is cheapest - FlyScout never touches your payment.",
  },
]

const CAPABILITIES = [
  {
    icon: Tags,
    title: "Every seller, compared",
    description:
      "See every seller offering the exact same flight, each with its own real price and logo - so the cheapest one is always obvious, never a guess.",
  },
  {
    icon: Repeat,
    title: "Round trips, priced honestly",
    description:
      'Pick your outbound from real options, then get return fares priced against that exact leg - never a vague "per leg" guess.',
  },
  {
    icon: SlidersHorizontal,
    title: "Preferences that stick",
    description:
      "Tell it your cabin class, airlines, or stop limit once - it remembers, and only applies them when you actually ask.",
  },
]

export default function Landing() {
  useDocumentTitle("FlyScout - Find, compare, fly cheaper")

  return (
    <div className="flex flex-col bg-background">
      <ThemeToggle className="fixed top-4 right-4 z-50" />

      {/* Hero - sized to its content (not a forced min-h-svh), so it
          doesn't leave a wall of empty space above "How it works" on
          shorter viewports. */}
      <section className="flex flex-col items-center justify-center gap-8 px-4 py-14 text-center sm:py-16">
        {/* Centered, same as the login/register pages. */}
        <BrandLogo withTagline />

        <div className="inline-flex items-center gap-2 rounded-full bg-card px-4 py-2 text-sm font-medium text-foreground shadow-sm ring-1 ring-border">
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
            <Sparkles className="h-3.5 w-3.5 text-white" />
          </span>
          Meet your flight search copilot
        </div>

        <h1 className="max-w-3xl text-4xl leading-tight font-extrabold tracking-tight text-foreground sm:text-5xl lg:text-6xl">
          <span className="bg-gradient-to-r from-[var(--brand-from)] to-[var(--brand-to)] bg-clip-text text-transparent">
            FlyScout
          </span>{" "}
          finds and filters flight options according to your needs.
        </h1>
      </section>

      {/* How it works */}
      <section className="px-4 py-10 sm:py-14">
        <div className="mx-auto max-w-5xl">
          <h2 className="text-center text-sm font-semibold tracking-widest text-primary uppercase">How it works</h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            Three steps between "where to?" and a booked seat.
          </p>

          <div className="mt-8 grid gap-10 sm:grid-cols-3 sm:gap-8">
            {FEATURES.map((feature) => (
              <div key={feature.title} className="flex flex-col items-center text-center sm:items-start sm:text-left">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
                  <feature.icon className="h-5 w-5 text-white" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-foreground">{feature.title}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{feature.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Capabilities - separate from the 3-step "how it works" flow above
          since these aren't steps everyone hits, they're what sets FlyScout
          apart once you're actually using it for a real trip. Same flat
          grid treatment as that section, not a special layout of its own. */}
      <section className="px-4 py-10 sm:py-14">
        <div className="mx-auto max-w-5xl">
          <h2 className="text-center text-sm font-semibold tracking-widest text-primary uppercase">
            Built for real trips
          </h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            Round trips, preferences, and real price comparison, handled properly.
          </p>

          <div className="mt-8 grid gap-10 sm:grid-cols-3 sm:gap-8">
            {CAPABILITIES.map((capability) => (
              <div key={capability.title} className="flex flex-col items-center text-center sm:items-start sm:text-left">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
                  <capability.icon className="h-5 w-5 text-white" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-foreground">{capability.title}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{capability.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Product preview - a static mockup of the chat UI, not live functionality */}
      <section className="px-4 py-10 sm:py-14">
        <div className="mx-auto max-w-2xl text-center">
          <h2 className="text-sm font-semibold tracking-widest text-primary uppercase">See it in action</h2>
          <p className="mt-3 text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            A real conversation, not a form.
          </p>
        </div>

        <div className="mx-auto mt-8 max-w-2xl overflow-hidden rounded-3xl border border-border bg-card shadow-xl">
          {/* macOS-style traffic-light window chrome - purely decorative,
              same "this is a window" framing device as the real dots, just
              colored the way people actually expect. */}
          <div className="flex items-center gap-1.5 border-b border-border px-4 py-3">
            <span className="h-2.5 w-2.5 rounded-full bg-[#FF5F57]" />
            <span className="h-2.5 w-2.5 rounded-full bg-[#FEBC2E]" />
            <span className="h-2.5 w-2.5 rounded-full bg-[#28C840]" />
          </div>

          <div className="space-y-4 p-6">
            <div className="flex justify-end">
              <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] px-4 py-2 text-left text-sm text-white">
                Round trip BOM to DEL, next Fri to Sun
              </div>
            </div>
            <div className="flex justify-start">
              <div className="max-w-[80%] rounded-2xl rounded-bl-sm border border-border bg-background px-4 py-2 text-left text-sm text-foreground">
                Here's your outbound - pick one and I'll price the return against it:
              </div>
            </div>

            {/* Illustrative outbound-selection mockup - matches FlightCard.tsx's
                real "outbound-summary" styling (dashed border, no independent
                price of its own) once a leg is picked. Fixed sample data. */}
            <div className="flex flex-col gap-3 rounded-2xl border border-dashed border-border bg-muted p-4 text-left sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-2 sm:w-28 sm:shrink-0">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-blue-500" />
                <div>
                  <div className="mb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                    Outbound
                  </div>
                  <div className="text-sm font-semibold text-foreground">IndiGo</div>
                  <div className="text-xs text-muted-foreground">6E 204</div>
                </div>
              </div>
              <div className="flex flex-1 items-center justify-center gap-6">
                <div className="text-center">
                  <div className="text-base font-bold tabular-nums text-foreground">06:15</div>
                  <div className="text-xs font-medium text-muted-foreground">BOM</div>
                </div>
                <div className="text-xs text-muted-foreground">2h 10m · Nonstop</div>
                <div className="text-center">
                  <div className="text-base font-bold tabular-nums text-foreground">08:25</div>
                  <div className="text-xs font-medium text-muted-foreground">DEL</div>
                </div>
              </div>
              <div className="text-xs text-muted-foreground italic sm:text-right">Priced with return below</div>
            </div>

            <div className="flex justify-start">
              <div className="max-w-[80%] rounded-2xl rounded-bl-sm border border-border bg-background px-4 py-2 text-left text-sm text-foreground">
                Return options, priced for your full round trip:
              </div>
            </div>

            {/* Illustrative return-flight mockup - fixed sample data, not a live search result.
                Both badges shown together, matching FlightCard.tsx's real "flex flex-wrap"
                treatment for when a flight happens to be both cheapest and fastest at once. */}
            <div className="flex flex-col gap-3 rounded-2xl border border-border bg-background p-4 text-left">
              <div className="flex flex-wrap items-center gap-2">
                <Badge
                  variant="outline"
                  className="gap-1 border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                >
                  <TrendingDown className="h-3 w-3" />
                  Cheapest
                </Badge>
                <Badge
                  variant="outline"
                  className="gap-1 border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400"
                >
                  <Zap className="h-3 w-3" />
                  Fastest
                </Badge>
              </div>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2 sm:w-28 sm:shrink-0">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-purple-500" />
                  <div>
                    <div className="text-sm font-semibold text-foreground">IndiGo</div>
                    <div className="text-xs text-muted-foreground">6E 611</div>
                  </div>
                </div>
                <div className="flex flex-1 items-center justify-center gap-6">
                  <div className="text-center">
                    <div className="text-base font-bold tabular-nums text-foreground">18:30</div>
                    <div className="text-xs font-medium text-muted-foreground">DEL</div>
                  </div>
                  <div className="text-xs text-muted-foreground">2h 15m · Nonstop</div>
                  <div className="text-center">
                    <div className="text-base font-bold tabular-nums text-foreground">20:45</div>
                    <div className="text-xs font-medium text-muted-foreground">BOM</div>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-4 sm:w-auto sm:flex-col sm:items-end sm:justify-center sm:gap-1.5">
                  <div className="text-right">
                    <div className="text-base font-bold tabular-nums text-foreground">₹9,850</div>
                    <div className="text-xs text-muted-foreground">round trip</div>
                  </div>
                  {/* Matches FlightCard.tsx's real CTA styling exactly - a
                      static label here, not a real link, since this is a
                      fixed-data illustration, not a live search result. */}
                  <span className="rounded-lg bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] px-4 py-2 text-sm font-medium text-white">
                    Select
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
        <p className="mt-4 text-center text-sm text-muted-foreground">Works the same for one-way searches.</p>
      </section>

      {/* Closing CTA */}
      <section className="px-4 py-10 text-center sm:py-14">
        <h2 className="text-2xl font-bold tracking-tight text-foreground sm:text-3xl">Ready to find your next flight?</h2>
        <p className="mx-auto mt-3 max-w-md text-muted-foreground">Free to search - no card required.</p>
        <div className="mt-5 flex flex-col justify-center gap-3 sm:flex-row">
          <Link to="/register" className={cn(buttonVariants({ className: "h-11 rounded-xl px-6 text-base font-semibold" }))}>
            Sign up
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            to="/login"
            className={cn(
              buttonVariants({
                variant: "outline",
                className: "h-11 rounded-xl bg-card px-6 text-base font-semibold",
              })
            )}
          >
            Sign in
          </Link>
        </div>
      </section>

      <footer className="border-t border-border px-4 py-5 text-center">
        <div className="flex items-center justify-center">
          <BrandLogo size="sm" />
        </div>
        <p className="mt-4 text-sm text-muted-foreground">
          © {new Date().getFullYear()} FlyScout. Flight data via Google Flights (SerpAPI).
        </p>
      </footer>
    </div>
  )
}
