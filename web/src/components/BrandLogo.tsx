import { Plane } from "lucide-react"

interface BrandLogoProps {
  withTagline?: boolean
  /** "sm" for a header-style lockup (e.g. landing page corner); "lg" (default) for a standalone hero. */
  size?: "sm" | "lg"
}

export function BrandLogo({ withTagline = false, size = "lg" }: BrandLogoProps) {
  const isSmall = size === "sm"
  return (
    <div className="flex items-center gap-3">
      <div
        className={`flex shrink-0 items-center justify-center rounded-2xl bg-primary ${
          isSmall ? "h-10 w-10 rounded-xl" : "h-14 w-14"
        }`}
      >
        <Plane
          className={isSmall ? "h-5 w-5 -rotate-45 text-primary-foreground" : "h-7 w-7 -rotate-45 text-primary-foreground"}
          strokeWidth={2}
        />
      </div>
      <div className="text-left">
        <div className={`font-bold tracking-tight text-foreground ${isSmall ? "text-xl" : "text-3xl"}`}>FlyScout</div>
        {withTagline && (
          <div className="text-xs font-semibold tracking-widest text-muted-foreground uppercase">
            Find, compare, fly cheaper.
          </div>
        )}
      </div>
    </div>
  )
}
