import { Link } from "react-router-dom"
import { ArrowLeft } from "lucide-react"

import { BrandLogo } from "@/components/BrandLogo"
import { ThemeToggle } from "@/components/ThemeToggle"
import { buttonVariants } from "@/components/ui/button"
import { useDocumentTitle } from "@/lib/useDocumentTitle"
import { cn } from "@/lib/utils"

// Was previously a silent <Navigate to="/" /> for any unmatched path - which
// works, but is an unexplained redirect rather than a deliberate "here's
// what happened" moment. A real 404 costs one small component and reads as
// intentional instead of accidental.
export default function NotFound() {
  useDocumentTitle("Page not found - FlyScout")

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 bg-background px-4 text-center">
      <ThemeToggle className="fixed top-4 right-4 z-50" />

      <BrandLogo />

      <div>
        <p className="text-sm font-semibold tracking-widest text-primary uppercase">404</p>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
          This page took a wrong turn.
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">There's no page at this address.</p>
      </div>

      <Link to="/" className={cn(buttonVariants({ className: "h-11 rounded-xl px-6 text-base font-semibold" }))}>
        <ArrowLeft className="h-4 w-4" />
        Back to FlyScout
      </Link>
    </div>
  )
}
