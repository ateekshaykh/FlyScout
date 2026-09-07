import { Link } from "react-router-dom"
import { ArrowRight, MessageCircle, ShieldCheck, Sparkles, TrendingDown } from "lucide-react"

import { BrandLogo } from "@/components/BrandLogo"
import { ThemeToggle } from "@/components/ThemeToggle"
import { buttonVariants } from "@/components/ui/button"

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
    title: "Book on the airline",
    description: "Click through to the airline's own site to finish - FlyScout never touches your payment.",
  },
]

export default function Landing() {
  return (
    <div className="flex flex-col bg-background">
      <ThemeToggle className="fixed top-4 right-4 z-50" />

      {/* Hero */}
      <section className="flex min-h-svh flex-col items-center justify-center gap-8 px-4 py-16 text-center">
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

        <div className="flex flex-col gap-3 sm:flex-row">
          <Link to="/register" className={buttonVariants({ className: "h-11 rounded-xl px-6 text-base font-semibold" })}>
            Sign up
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            to="/login"
            className={buttonVariants({
              variant: "outline",
              className: "h-11 rounded-xl bg-card px-6 text-base font-semibold",
            })}
          >
            Sign in
          </Link>
        </div>
      </section>

      {/* How it works */}
      <section className="px-4 py-20 sm:py-28">
        <div className="mx-auto max-w-5xl">
          <h2 className="text-center text-sm font-semibold tracking-widest text-primary uppercase">How it works</h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            Three steps between "where to?" and a booked seat.
          </p>

          <div className="mt-14 grid gap-10 sm:grid-cols-3 sm:gap-8">
            {FEATURES.map((feature) => (
              <div key={feature.title} className="flex flex-col items-center text-center sm:items-start sm:text-left">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <feature.icon className="h-5 w-5" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-foreground">{feature.title}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{feature.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Product preview - a static mockup of the chat UI, not live functionality */}
      <section className="px-4 py-20 sm:py-28">
        <div className="mx-auto max-w-2xl text-center">
          <h2 className="text-sm font-semibold tracking-widest text-primary uppercase">See it in action</h2>
          <p className="mt-3 text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            A real conversation, not a form.
          </p>
        </div>

        <div className="mx-auto mt-12 max-w-2xl overflow-hidden rounded-3xl border border-border bg-card shadow-xl">
          <div className="flex items-center gap-1.5 border-b border-border px-4 py-3">
            <span className="h-2.5 w-2.5 rounded-full bg-border" />
            <span className="h-2.5 w-2.5 rounded-full bg-border" />
            <span className="h-2.5 w-2.5 rounded-full bg-border" />
          </div>

          <div className="space-y-4 p-6">
            <div className="flex justify-end">
              <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-primary px-4 py-2 text-left text-sm text-primary-foreground">
                Find one-way flights BOM to DEL tomorrow
              </div>
            </div>
            <div className="flex justify-start">
              <div className="max-w-[80%] rounded-2xl rounded-bl-sm border border-border bg-background px-4 py-2 text-left text-sm text-foreground">
                Found 5 options for tomorrow. Here's the best fare:
              </div>
            </div>

            {/* Illustrative flight-card mockup - fixed sample data, not a live search result. */}
            <div className="flex flex-col gap-3 rounded-2xl border border-border bg-background p-4 text-left sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-2 sm:w-28 sm:shrink-0">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-blue-500" />
                <div>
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
              <div className="text-right sm:w-24 sm:shrink-0">
                <div className="text-base font-bold tabular-nums text-foreground">₹4,599</div>
                <div className="text-xs text-muted-foreground">per person</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Closing CTA */}
      <section className="px-4 py-20 text-center sm:py-28">
        <h2 className="text-2xl font-bold tracking-tight text-foreground sm:text-3xl">Ready to find your next fare?</h2>
        <p className="mx-auto mt-3 max-w-md text-muted-foreground">Free to search - no card required to sign up.</p>
        <div className="mt-8 flex justify-center">
          <Link to="/register" className={buttonVariants({ className: "h-11 rounded-xl px-6 text-base font-semibold" })}>
            Sign up
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </section>

      <footer className="border-t border-border px-4 py-8 text-center">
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
