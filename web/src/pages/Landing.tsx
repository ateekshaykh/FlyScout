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

      <div className="inline-flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-sm ring-1 ring-slate-200">
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-sky-500 to-purple-600">
          <Sparkles className="h-3.5 w-3.5 text-white" />
        </span>
        Meet your flight search copilot
      </div>

      <h1 className="max-w-3xl text-4xl leading-tight font-extrabold tracking-tight text-slate-900 sm:text-5xl lg:text-6xl">
        <span className="bg-gradient-to-r from-sky-500 to-purple-600 bg-clip-text text-transparent">FlyScout</span>{" "}
        finds and filters flight options according to your needs.
      </h1>

      <div className="flex flex-col gap-3 sm:flex-row">
        <Link
          to="/register"
          className={buttonVariants({
            className: "h-11 rounded-xl bg-slate-900 px-6 text-base font-semibold hover:bg-slate-800",
          })}
        >
          Sign up
          <ArrowRight className="h-4 w-4" />
        </Link>
        <Link
          to="/login"
          className={buttonVariants({
            variant: "outline",
            className: "h-11 rounded-xl border-slate-300 bg-white px-6 text-base font-semibold text-slate-900",
          })}
        >
          Sign in
        </Link>
      </div>
    </div>
  )
}
