import { useEffect, useRef, useState } from "react"
import type { CSSProperties } from "react"
import { Send, TrendingDown, Zap } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

/* The landing page's "See it in action" window: a scripted, auto-playing chat
   that types a message into the input, sends it, shows the assistant
   "thinking", streams its reply, and drops in the flight cards - the same
   beats as the real dashboard. Plain React state + timers (no animation
   library); only the block being typed re-renders. Illustrative sample data,
   not a live search. Plays once, when the window is ~40% on screen; under
   prefers-reduced-motion it renders the finished conversation instead. */

const USER_TEXT = "Round trip BOM to DEL, next Fri to Sun"
const REPLY_OUTBOUND = "Here's your outbound - pick one and I'll price the return against it:"
const REPLY_RETURN = "Return options, priced for your full round trip:"

type BubbleBlock = { id: string; kind: "user" | "assistant"; text: string } | { id: string; kind: "typing" }
type Block = BubbleBlock | { id: string; kind: "outbound" } | { id: string; kind: "return" }

const FINAL_BLOCKS: Block[] = [
  { id: "user", kind: "user", text: USER_TEXT },
  { id: "a1", kind: "assistant", text: REPLY_OUTBOUND },
  { id: "outbound", kind: "outbound" },
  { id: "a2", kind: "assistant", text: REPLY_RETURN },
  { id: "return", kind: "return" },
]

const prefersReducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches

function Bubbles({ block }: { block: BubbleBlock }) {
  switch (block.kind) {
    case "user":
      return (
        <div className="flex justify-end">
          <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] px-4 py-2 text-left text-sm text-white">
            {block.text}
          </div>
        </div>
      )
    case "assistant":
      return (
        <div className="flex justify-start">
          <div className="max-w-[80%] rounded-2xl rounded-bl-sm border border-border bg-background px-4 py-2 text-left text-sm text-foreground">
            {block.text}
          </div>
        </div>
      )
    case "typing":
      // Same three bouncing dots as the real chat's pending indicator.
      return (
        <div className="flex justify-start">
          <div className="flex items-center gap-1 rounded-2xl rounded-bl-sm border border-border bg-background px-4 py-3">
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.3s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.15s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground" />
          </div>
        </div>
      )
  }
}

// Matches FlightCard.tsx's real "outbound-summary" styling (dashed border, no
// independent price of its own) once a leg is picked. Fixed sample data.
function OutboundCard() {
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-dashed border-border bg-muted p-4 text-left sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-2 sm:w-28 sm:shrink-0">
        <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-blue-500" />
        <div>
          <div className="mb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">Outbound</div>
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
  )
}

// Fixed sample return option. Both badges shown together, matching
// FlightCard.tsx's real "flex flex-wrap" treatment for a flight that happens
// to be both cheapest and fastest.
function ReturnCard({ selectHint }: { selectHint: boolean }) {
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-border bg-background p-4 text-left">
      <div className="flex flex-wrap items-center gap-2">
        <Badge
          variant="outline"
          className="mock-pop gap-1 border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
          style={{ "--pop-delay": "250ms" } as CSSProperties}
        >
          <TrendingDown className="h-3 w-3" />
          Cheapest
        </Badge>
        <Badge
          variant="outline"
          className="mock-pop gap-1 border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400"
          style={{ "--pop-delay": "400ms" } as CSSProperties}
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
          {/* Matches FlightCard.tsx's real CTA styling - a static label, not a
              link. selectHint nudges it at the end, as if about to be clicked. */}
          <span
            className={cn(
              "rounded-lg bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] px-4 py-2 text-sm font-medium text-white transition duration-300",
              selectHint && "scale-105 shadow-lg ring-2 ring-primary/40",
            )}
          >
            Select
          </span>
        </div>
      </div>
    </div>
  )
}

function Conversation({ blocks, selectHint }: { blocks: Block[]; selectHint: boolean }) {
  return (
    <div className="space-y-4 p-6">
      {blocks.map((block) => (
        <div key={block.id} className="mock-in">
          {block.kind === "return" ? (
            <ReturnCard selectHint={selectHint} />
          ) : block.kind === "outbound" ? (
            <OutboundCard />
          ) : (
            <Bubbles block={block} />
          )}
        </div>
      ))}
    </div>
  )
}

export function ChatMockup() {
  const rootRef = useRef<HTMLDivElement | null>(null)
  const [reduced] = useState(prefersReducedMotion)
  const [started, setStarted] = useState(false)
  const [blocks, setBlocks] = useState<Block[]>(() => (reduced ? FINAL_BLOCKS : []))
  const [draft, setDraft] = useState("")
  const [selectHint, setSelectHint] = useState(false)

  // Start once, when the window is mostly on screen.
  useEffect(() => {
    const el = rootRef.current
    if (!el || reduced || typeof IntersectionObserver === "undefined") return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setStarted(true)
          observer.disconnect()
        }
      },
      { threshold: 0.4 },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [reduced])

  // The script. Every step is a timer, all cleared on unmount - a cleared
  // timer never resolves, so a cancelled run simply stops (and under
  // StrictMode's dev double-run, the first run dies during its opening wait).
  useEffect(() => {
    if (!started) return
    const timers = new Set<number>()
    const wait = (ms: number) =>
      new Promise<void>((resolve) => {
        const id = window.setTimeout(() => {
          timers.delete(id)
          resolve()
        }, ms)
        timers.add(id)
      })
    const add = (block: Block) => setBlocks((prev) => [...prev, block])
    const remove = (id: string) => setBlocks((prev) => prev.filter((b) => b.id !== id))

    async function typeIntoInput(text: string) {
      for (let i = 1; i <= text.length; i++) {
        await wait(26 + (i % 3) * 8) // slight rhythm, like a real person
        setDraft(text.slice(0, i))
      }
    }

    async function streamReply(id: string, text: string) {
      const words = text.split(" ")
      add({ id, kind: "assistant", text: words[0] })
      for (let i = 2; i <= words.length; i++) {
        await wait(42)
        const partial = words.slice(0, i).join(" ")
        setBlocks((prev) => prev.map((b) => (b.id === id && b.kind === "assistant" ? { ...b, text: partial } : b)))
      }
    }

    async function play() {
      await wait(500)
      await typeIntoInput(USER_TEXT)
      await wait(350)
      setDraft("")
      add({ id: "user", kind: "user", text: USER_TEXT })

      await wait(450)
      add({ id: "typing-1", kind: "typing" })
      await wait(1000)
      remove("typing-1")
      await streamReply("a1", REPLY_OUTBOUND)

      await wait(350)
      add({ id: "outbound", kind: "outbound" })

      await wait(1100)
      add({ id: "typing-2", kind: "typing" })
      await wait(800)
      remove("typing-2")
      await streamReply("a2", REPLY_RETURN)

      await wait(350)
      add({ id: "return", kind: "return" })
      await wait(1600)
      setSelectHint(true)
    }
    void play()

    return () => timers.forEach((id) => window.clearTimeout(id))
  }, [started])

  return (
    <div ref={rootRef} className="overflow-hidden rounded-3xl border border-border bg-card shadow-xl">
      {/* macOS-style traffic-light window chrome - purely decorative. */}
      <div className="flex items-center gap-1.5 border-b border-border px-4 py-3">
        <span className="h-2.5 w-2.5 rounded-full bg-[#FF5F57]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#FEBC2E]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#28C840]" />
      </div>

      {/* Screen readers get the finished exchange once, not every typed letter. */}
      <p className="sr-only">
        Example conversation. You: {USER_TEXT}. FlyScout: {REPLY_OUTBOUND} an IndiGo outbound flight, BOM to DEL at 06:15.{" "}
        {REPLY_RETURN} an IndiGo return, DEL to BOM at 18:30, cheapest and fastest, 9,850 rupees round trip.
      </p>

      <div aria-hidden="true">
        {/* An invisible copy of the FINISHED conversation sits in the same grid
            cell as the live one, so the window is already its final height
            from the start - nothing below it jumps as messages arrive. */}
        <div className="grid">
          {!reduced && (
            <div className="invisible col-start-1 row-start-1">
              <Conversation blocks={FINAL_BLOCKS} selectHint={false} />
            </div>
          )}
          <div className="col-start-1 row-start-1 self-start">
            <Conversation blocks={blocks} selectHint={selectHint} />
          </div>
        </div>

        {/* Input bar, like the real chat's: the message is typed here, then sent.
            The caret blinks the whole time, as in a focused input, so the
            window reads as a live chat even before and after the typing. */}
        <div
          className={cn(
            "mx-6 mb-6 flex items-center gap-2 rounded-2xl border bg-background p-2 transition-colors",
            reduced ? "border-border" : "border-ring/60 ring-3 ring-ring/20",
          )}
        >
          <div className="flex flex-1 items-center px-3 py-2 text-left text-sm">
            {draft && <span className="text-foreground">{draft}</span>}
            {!reduced && <span className="mock-caret ml-px inline-block h-4 w-px shrink-0 bg-foreground" />}
            {!draft && <span className="ml-1 text-muted-foreground">Ask FlyScout anything</span>}
          </div>
          <span
            className={cn(
              "flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] text-white transition-opacity",
              draft ? "opacity-100" : "opacity-50",
            )}
          >
            <Send className="h-4 w-4" />
          </span>
        </div>
      </div>
    </div>
  )
}
