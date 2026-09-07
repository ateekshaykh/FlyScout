import { Link } from "react-router-dom"
import { ArrowRight, Sparkles } from "lucide-react"

import { BrandLogo } from "@/components/BrandLogo"
import { buttonVariants } from "@/components/ui/button"

export default function Landing() {
  return (
    <div
      className="flex min-h-svh flex-col items-center justify-center gap-8 px-4 py-16 text-center"
      style={{
        backgroundColor: "#f0f9ff",
        backgroundImage:
          "linear-gradient(to bottom right, rgba(56,189,248,0.14), transparent 60%), " +
          "linear-gradient(to right, rgba(15,23,42,0.05) 1px, transparent 1px), " +
          "linear-gradient(to bottom, rgba(15,23,42,0.05) 1px, transparent 1px)",
        backgroundSize: "auto, 40px 40px, 40px 40px",
      }}
    >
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
    </div>
  )
}
