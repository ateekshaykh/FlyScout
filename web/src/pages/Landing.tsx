import { Link } from "react-router-dom"
import { ArrowRight, MessageCircle, Repeat, ShieldCheck, SlidersHorizontal, Sparkles, Tags, TrendingDown } from "lucide-react"

import { BrandLogo } from "@/components/BrandLogo"
import { ChatMockup } from "@/components/ChatMockup"
import { Reveal } from "@/components/Reveal"
import { ThemeToggle } from "@/components/ThemeToggle"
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
        <Reveal>
          <BrandLogo withTagline />
        </Reveal>

        <Reveal className="inline-flex items-center gap-2 rounded-full bg-card px-4 py-2 text-sm font-medium text-foreground shadow-sm ring-1 ring-border">
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
            <Sparkles className="h-3.5 w-3.5 text-white" />
          </span>
          Meet your flight search copilot
        </Reveal>

        <Reveal className="max-w-3xl">
          <h1 className="max-w-3xl text-4xl leading-tight font-extrabold tracking-tight text-foreground sm:text-5xl lg:text-6xl">
            <span className="bg-gradient-to-r from-[var(--brand-from)] to-[var(--brand-to)] bg-clip-text text-transparent">
              FlyScout
            </span>{" "}
            finds and filters flight options according to your needs.
          </h1>
        </Reveal>
      </section>

      {/* How it works */}
      <section className="px-4 py-10 sm:py-14">
        <div className="mx-auto max-w-5xl">
          <Reveal>
            <h2 className="text-center text-sm font-semibold tracking-widest text-primary uppercase">How it works</h2>
            <p className="mx-auto mt-3 max-w-2xl text-center text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
              Three steps between "where to?" and a booked seat.
            </p>
          </Reveal>

          <div className="mt-8 grid gap-10 sm:grid-cols-3 sm:gap-8">
            {FEATURES.map((feature) => (
              <Reveal key={feature.title} className="flex flex-col items-center text-center sm:items-start sm:text-left">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
                  <feature.icon className="h-5 w-5 text-white" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-foreground">{feature.title}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{feature.description}</p>
              </Reveal>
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
          <Reveal>
            <h2 className="text-center text-sm font-semibold tracking-widest text-primary uppercase">
              Built for real trips
            </h2>
            <p className="mx-auto mt-3 max-w-2xl text-center text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
              Round trips, preferences, and real price comparison, handled properly.
            </p>
          </Reveal>

          <div className="mt-8 grid gap-10 sm:grid-cols-3 sm:gap-8">
            {CAPABILITIES.map((capability) => (
              <Reveal key={capability.title} className="flex flex-col items-center text-center sm:items-start sm:text-left">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
                  <capability.icon className="h-5 w-5 text-white" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-foreground">{capability.title}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{capability.description}</p>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Product preview - a scripted mockup of the chat UI, not live functionality */}
      <section className="px-4 py-10 sm:py-14">
        <Reveal className="mx-auto max-w-2xl text-center">
          <h2 className="text-sm font-semibold tracking-widest text-primary uppercase">See it in action</h2>
          <p className="mt-3 text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            A real conversation, not a form.
          </p>
        </Reveal>

        {/* The window rises in as a whole; the conversation inside then plays
            itself once it's mostly on screen (see ChatMockup.tsx). */}
        <Reveal className="mx-auto mt-8 max-w-2xl">
          <ChatMockup />
        </Reveal>
        <p className="mt-4 text-center text-sm text-muted-foreground">Works the same for one-way searches.</p>
      </section>

      {/* Closing CTA */}
      <section className="px-4 py-10 text-center sm:py-14">
        <Reveal>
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

        </Reveal>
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
