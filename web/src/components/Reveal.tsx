import { useEffect, useRef } from "react"
import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

// Styles live in index.css (.reveal) - opacity + transform only, and switched
// off under prefers-reduced-motion.

const DEFAULT_STEP_MS = 120

// One observer shared by every <Reveal> on the page. Each element reveals
// only once IT scrolls into view (so nothing plays off-screen), and elements
// that cross into view in the same callback - a hero's stacked pieces, a row
// of cards, the first bubbles of the mockup on a tall screen - are staggered
// top-to-bottom, each `step` ms after the last. Fire-once: revealed elements
// are unobserved and never flicker off when scrolling back up.
let sharedObserver: IntersectionObserver | null = null

function getObserver(): IntersectionObserver | null {
  if (typeof IntersectionObserver === "undefined") return null
  sharedObserver ??= new IntersectionObserver(
    (entries) => {
      const entering = entries
        .filter((entry) => entry.isIntersecting)
        .sort(
          (a, b) => a.boundingClientRect.top - b.boundingClientRect.top || a.boundingClientRect.left - b.boundingClientRect.left,
        )
      entering.forEach((entry, order) => {
        const el = entry.target as HTMLElement
        const step = Number(el.dataset.revealStep) || DEFAULT_STEP_MS
        el.style.setProperty("--reveal-delay", `${order * step}ms`)
        // An attribute (not a class) so React re-renders never wipe it.
        el.dataset.inView = "true"
        sharedObserver?.unobserve(el)
      })
    },
    { threshold: 0.15, rootMargin: "0px 0px -8% 0px" },
  )
  return sharedObserver
}

/** Fades/slides its content up the first time it scrolls into view. `step`
 * (ms) is the stagger between siblings that enter together. */
export function Reveal({ step, className, children }: { step?: number; className?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = getObserver()
    if (!observer) {
      // No IntersectionObserver: never leave content hidden.
      el.dataset.inView = "true"
      return
    }
    observer.observe(el)
    return () => observer.unobserve(el)
  }, [])

  return (
    <div ref={ref} data-reveal-step={step} className={cn("reveal", className)}>
      {children}
    </div>
  )
}
