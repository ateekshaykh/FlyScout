import { useEffect, useRef, useState } from "react"
import type { FormEvent, KeyboardEvent } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { IndianRupee, Plane, Repeat, Send, SlidersHorizontal, TrendingDown } from "lucide-react"

import { FlightCard } from "@/components/FlightCard"
import { Button } from "@/components/ui/button"
import { API_BASE_URL, getChatMessages, getWsTicket, type StoredChatMessage } from "@/lib/api"
import { safeExternalUrl } from "@/lib/safeUrl"
import { useAuth } from "@/lib/auth-context"
import {
  airlineDotColor,
  deriveRoute,
  findCheapestIndex,
  findFastestIndex,
  formatPrice,
  type FlightCardData,
  type RouteInfo,
} from "@/lib/flights"

interface ResellerOption {
  book_with: string
  price: number
  url: string
  // SerpAPI reuses the same field for both: the operating airline's own
  // logo, or (for an OTA/partner seller) that seller's own brand logo -
  // see backend/flight_search.py's get_reseller_options. null falls back
  // to a plain colored dot, same treatment as a missing airline logo.
  logo: string | null
}

/** Same img-with-fallback-dot treatment FlightCard's AirlineBadge uses,
 * just generalized to any seller name (airline or OTA) rather than only
 * an airline - a broken/missing logo should never break the row layout. */
function SellerLogo({ name, logoUrl }: { name: string; logoUrl: string | null }) {
  const [failed, setFailed] = useState(false)

  if (logoUrl && !failed) {
    return <img src={logoUrl} alt={name} className="h-6 w-auto max-w-16 shrink-0 object-contain" onError={() => setFailed(true)} />
  }

  return <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${airlineDotColor(name)}`} aria-hidden="true" />
}

type ChatItem =
  | { kind: "user"; id: string; text: string }
  | { kind: "assistant"; id: string; text: string }
  | { kind: "flights"; id: string; outbound: FlightCardData | null; flights: FlightCardData[] }
  // Round-trip outbound leg CANDIDATES, awaiting the user's pick - see
  // FlightCard's "outbound-option" variant and select_outbound_flight
  // (backend/flight_search.py).
  | { kind: "outbound-options"; id: string; options: FlightCardData[] }
  // The other sellers for ONE specific flight (see FlightCard's "Compare
  // sellers" button and get_reseller_options), cheapest first.
  | { kind: "reseller-options"; id: string; index: number; currency: string; sellers: ResellerOption[] }
  | { kind: "notice"; id: string; text: string; tone: "system" | "error" }

// chatId is read at connect-time (including on the auto-reconnect below), not
// baked in once - so a dropped connection reconnects into the SAME chat
// rather than silently starting a second one (see chatIdRef in ChatPanel).
function wsUrl(ticket: string, chatId: string | null): string {
  const url = new URL(API_BASE_URL)
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
  url.pathname = "/api/ws/chat"
  const params = new URLSearchParams({ ticket })
  if (chatId) params.set("chat_id", chatId)
  url.search = `?${params.toString()}`
  return url.toString()
}

let nextId = 0
const uid = () => `${Date.now()}-${nextId++}`

/** A persisted chat_messages row -> the same ChatItem shape live messages
 * already use, so hydrated history and a live turn render identically. */
function storedMessageToChatItem(row: StoredChatMessage): ChatItem {
  switch (row.kind) {
    case "user":
      return { kind: "user", id: uid(), text: row.text ?? "" }
    case "assistant":
      return { kind: "assistant", id: uid(), text: row.text ?? "" }
    case "flights": {
      const payload = row.payload as { outbound: FlightCardData | null; flights: FlightCardData[] } | null
      return { kind: "flights", id: uid(), outbound: payload?.outbound ?? null, flights: payload?.flights ?? [] }
    }
    case "outbound_options": {
      const payload = row.payload as { options: FlightCardData[] } | null
      return { kind: "outbound-options", id: uid(), options: payload?.options ?? [] }
    }
    case "reseller_options": {
      const payload = row.payload as { index: number; currency: string; sellers: ResellerOption[] } | null
      return {
        kind: "reseller-options",
        id: uid(),
        index: payload?.index ?? 0,
        currency: payload?.currency ?? "INR",
        sellers: payload?.sellers ?? [],
      }
    }
    case "notice":
      return { kind: "notice", id: uid(), text: row.text ?? "", tone: row.tone === "error" ? "error" : "system" }
  }
}

// Shown as clickable chips in the empty state - varied enough to show off
// what the assistant actually handles (a plain search, a round trip with
// passengers/cabin class, a budget constraint), not just the one query the
// old placeholder text quoted. Each gets its own icon so four otherwise-
// identical text pills are actually scannable at a glance.
const PROMPT_SUGGESTIONS = [
  { icon: Plane, text: "Find one-way flights BOM to DEL tomorrow" },
  { icon: Repeat, text: "Round trip NYC to London next month, 2 passengers, business class" },
  { icon: TrendingDown, text: "Cheapest flights from Delhi to Bangkok next week" },
  { icon: IndianRupee, text: "Flights from San Francisco to Tokyo under ₹80,000" },
]

// Exact text the agent is instructed (see backend/agent.py) to recognize as
// an explicit, unambiguous request to apply the user's saved preferences to
// THIS search - preferences are never applied automatically, only on a
// request like this one. Appended to the draft (not sent on its own) so the
// user still sees and sends it themselves, same as picking an outbound
// option appends to the message rather than firing a hidden side-channel.
const APPLY_PREFERENCES_PHRASE = "Apply my saved preferences to this search."

interface ChatPanelProps {
  /** The chat to resume/append to, or null to start a brand-new one (the
   * backend creates its row lazily, on the first message - see onChatMeta). */
  chatId: string | null
  onRouteUpdate?: (route: RouteInfo | null) => void
  /** Fired once a chat_id is known - either echoed back for chatId, or
   * assigned by the backend the moment a brand-new chat gets its first
   * message. Lets the page keep the URL/sidebar in sync without a refetch. */
  onChatMeta?: (chat: { id: string; title: string }) => void
}

export function ChatPanel({ chatId, onRouteUpdate, onChatMeta }: ChatPanelProps) {
  const { token, user } = useAuth()
  const firstName = user?.name.trim().split(/\s+/)[0]
  const [items, setItems] = useState<ChatItem[]>([])
  const [connected, setConnected] = useState(false)
  const [pending, setPending] = useState(false)
  const [input, setInput] = useState("")
  // Only relevant when resuming (chatId set on mount) - false to hold off
  // showing the empty-state prompt chips until we know whether there's
  // actually history to show instead.
  const [historyLoaded, setHistoryLoaded] = useState(!chatId)
  // Chat-item ids of "outbound-options" groups where the user has already
  // clicked Select on one card - disables the rest of that group's buttons
  // so a double-click (or picking two different ones) can't fire two
  // separate return-flight searches for the same round trip.
  const [resolvedOutboundGroups, setResolvedOutboundGroups] = useState<Set<string>>(new Set())

  const wsRef = useRef<WebSocket | null>(null)
  const currentAssistantId = useRef<string | null>(null)
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const formRef = useRef<HTMLFormElement | null>(null)
  // Starts as the chatId prop; updated in place once the backend assigns
  // one for a brand-new chat. A ref (not state) because it must be readable
  // synchronously from connect() below, including on auto-reconnect,
  // without retriggering the connection effect itself.
  const chatIdRef = useRef<string | null>(chatId)
  // Latest parent callbacks, read from the socket handler below. Kept in refs
  // so the connection effect can depend on [token] alone - listing the
  // callbacks there would reopen the socket whenever the parent re-renders.
  const onRouteUpdateRef = useRef(onRouteUpdate)
  const onChatMetaRef = useRef(onChatMeta)
  useEffect(() => {
    onRouteUpdateRef.current = onRouteUpdate
    onChatMetaRef.current = onChatMeta
  })

  // Hydrate a resumed chat's transcript once, before/while the socket
  // connects. chatId is fixed for this component's lifetime - Dashboard
  // remounts <ChatPanel> (via a key change) whenever the user switches
  // chats, rather than changing this prop in place.
  useEffect(() => {
    if (!chatId) return
    let cancelled = false
    getChatMessages(chatId)
      .then((rows) => {
        if (cancelled) return
        const mapped = rows.map(storedMessageToChatItem)
        setItems(mapped)
        const lastFlights = [...mapped].reverse().find((item) => item.kind === "flights")
        if (lastFlights?.kind === "flights") onRouteUpdate?.(deriveRoute(lastFlights.flights, lastFlights.outbound))
      })
      .catch(() => {
        if (cancelled) return
        setItems((prev) => [
          ...prev,
          { kind: "notice", id: uid(), text: "Couldn't load this chat's history.", tone: "error" },
        ])
      })
      .finally(() => {
        if (!cancelled) setHistoryLoaded(true)
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- chatId is fixed per mount; see comment above
  }, [])

  useEffect(() => {
    if (!token) return
    let cancelled = false

    // Reconnect delay doubles from 1.5s up to 30s and resets once a socket
    // actually opens - so a brief outage recovers fast, while a rejected
    // connection (e.g. the per-user open-socket cap, or rate-limited ticket
    // requests) quiets down instead of hammering the API every 1.5s forever.
    let attempt = 0
    const nextRetryDelay = () => Math.min(1500 * 2 ** attempt++, 30000)

    async function connect() {
      // A fresh single-use ticket per attempt, including auto-reconnects.
      let ticket: string
      try {
        ticket = await getWsTicket()
      } catch {
        if (!cancelled) setTimeout(connect, nextRetryDelay())
        return
      }
      if (cancelled) return
      const socket = new WebSocket(wsUrl(ticket, chatIdRef.current))
      wsRef.current = socket

      socket.onopen = () => {
        attempt = 0
        setConnected(true)
      }

      socket.onclose = () => {
        setConnected(false)
        if (!cancelled) setTimeout(connect, nextRetryDelay())
      }

      socket.onerror = () => socket.close()

      socket.onmessage = (event) => {
        const data = JSON.parse(event.data) as
          | { type: "text"; text: string }
          | { type: "flights"; outbound: FlightCardData | null; flights: FlightCardData[] }
          | { type: "outbound_options"; options: FlightCardData[] }
          | { type: "reseller_options"; index: number; currency: string; sellers: ResellerOption[] }
          | { type: "chat_meta"; chat_id: string; title: string }
          | { type: "done" }
          | { type: "error"; text: string }

        if (data.type === "text") {
          // IMPORTANT: don't mutate currentAssistantId.current inside the
          // setItems updater - React (in StrictMode) invokes updater
          // functions twice, and a side effect inside one leaks into the
          // second call, making it think an item already exists that was
          // never actually committed (silently dropping every message).
          // Decide/mutate here, in the (non-double-invoked) event handler,
          // and keep the updater itself pure.
          if (currentAssistantId.current) {
            const id = currentAssistantId.current
            setItems((prev) =>
              prev.map((item) => (item.kind === "assistant" && item.id === id ? { ...item, text: item.text + data.text } : item)),
            )
          } else {
            const id = uid()
            currentAssistantId.current = id
            setItems((prev) => [...prev, { kind: "assistant", id, text: data.text }])
          }
        } else if (data.type === "flights") {
          setItems((prev) => [...prev, { kind: "flights", id: uid(), outbound: data.outbound, flights: data.flights }])
          onRouteUpdateRef.current?.(deriveRoute(data.flights, data.outbound))
        } else if (data.type === "outbound_options") {
          setItems((prev) => [...prev, { kind: "outbound-options", id: uid(), options: data.options }])
        } else if (data.type === "reseller_options") {
          setItems((prev) => [
            ...prev,
            { kind: "reseller-options", id: uid(), index: data.index, currency: data.currency, sellers: data.sellers },
          ])
        } else if (data.type === "chat_meta") {
          chatIdRef.current = data.chat_id
          onChatMetaRef.current?.({ id: data.chat_id, title: data.title })
        } else if (data.type === "done") {
          currentAssistantId.current = null
          setPending(false)
        } else if (data.type === "error") {
          setItems((prev) => [...prev, { kind: "notice", id: uid(), text: data.text, tone: "error" }])
          setPending(false)
        }
      }
    }

    connect()
    return () => {
      cancelled = true
      wsRef.current?.close()
    }
  }, [token])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" })
  }, [items])

  // Pulled out from handleSubmit so a prompt-chip click can send its own
  // text directly, rather than going through setInput() first (which
  // wouldn't be visible to a same-tick send call - React state updates
  // aren't synchronous).
  function sendMessage(text: string) {
    const trimmed = text.trim()
    if (!trimmed || wsRef.current?.readyState !== WebSocket.OPEN) return
    setItems((prev) => [...prev, { kind: "user", id: uid(), text: trimmed }])
    currentAssistantId.current = null
    setPending(true)
    wsRef.current.send(trimmed)
    setInput("")
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    sendMessage(input)
  }

  // Clicking Select on an outbound-option card sends this exact, structured
  // text rather than opening a link (there's no URL to open yet - nothing's
  // bookable until a return search runs against the chosen outbound) - the
  // agent is instructed to recognize this precise phrasing and call
  // select_outbound_flight immediately, no confirmation round-trip needed.
  function handleSelectOutbound(itemId: string, optionIndex: number) {
    setResolvedOutboundGroups((prev) => new Set(prev).add(itemId))
    sendMessage(`Use outbound option ${optionIndex} for this round trip.`)
  }

  // Clicking "Compare sellers" on the cheapest flight card sends this exact,
  // structured text - the agent is instructed to recognize it and call
  // get_reseller_options immediately, no confirmation round-trip needed.
  // Same pattern as handleSelectOutbound above.
  function handleShowResellers(optionIndex: number) {
    sendMessage(`Show booking options for option ${optionIndex}.`)
  }

  // Toggles APPLY_PREFERENCES_PHRASE on the end of the current draft rather
  // than sending anything immediately - the user still reviews and sends
  // it themselves. Clicking again while it's already appended removes it,
  // so the button doubles as a visible on/off indicator for this message.
  function toggleApplyPreferences() {
    setInput((prev) => {
      const trimmed = prev.trimEnd()
      if (trimmed === APPLY_PREFERENCES_PHRASE || trimmed.endsWith(` ${APPLY_PREFERENCES_PHRASE}`)) {
        return trimmed.slice(0, -APPLY_PREFERENCES_PHRASE.length).trimEnd()
      }
      return trimmed ? `${trimmed} ${APPLY_PREFERENCES_PHRASE}` : trimmed
    })
  }

  // Belt-and-braces: explicitly submit on Enter rather than relying on the
  // browser's implicit form submission (which some environments don't
  // trigger reliably for a single-input form).
  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    // e.keyCode is deprecated but kept as a fallback - some input methods
    // (IMEs, certain automation/assistive tooling) don't populate e.key.
    const isEnter = e.key === "Enter" || e.keyCode === 13
    if (isEnter && !e.shiftKey) {
      e.preventDefault()
      formRef.current?.requestSubmit()
    }
  }

  // Drives both the button's visibility (only while there's a draft to
  // attach the phrase to) and its pressed/active look (whether it's
  // currently appended) - purely a UI read of `input`, no separate state.
  const trimmedInput = input.trim()
  const preferencesApplied =
    trimmedInput === APPLY_PREFERENCES_PHRASE || trimmedInput.endsWith(` ${APPLY_PREFERENCES_PHRASE}`)

  return (
    <div className="flex h-full flex-col">
      <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-6 sm:px-8">
        {historyLoaded && items.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center gap-6 text-center">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
              <Plane className="h-8 w-8 -rotate-45 text-white" strokeWidth={2} />
            </div>

            <div>
              <h2 className="text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
                {firstName ? `Where are we flying, ${firstName}?` : "Where are we flying?"}
              </h2>
              <p className="mt-2 text-sm text-muted-foreground">Ask naturally, or start with an example:</p>
            </div>

            <div className="flex flex-wrap justify-center gap-2 px-4">
              {PROMPT_SUGGESTIONS.map(({ icon: Icon, text }) => (
                <button
                  key={text}
                  type="button"
                  onClick={() => sendMessage(text)}
                  disabled={!connected}
                  className="flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-sm text-foreground outline-none transition hover:border-primary/50 hover:bg-muted focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
                >
                  <Icon className="h-3.5 w-3.5 text-primary" />
                  {text}
                </button>
              ))}
            </div>
          </div>
        )}
        {items.map((item) => {
          if (item.kind === "user") {
            return (
              <div key={item.id} className="flex justify-end">
                <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] px-4 py-2 text-sm text-white">
                  {item.text}
                </div>
              </div>
            )
          }
          if (item.kind === "assistant") {
            return (
              <div key={item.id} className="flex justify-start">
                <div className="prose prose-sm dark:prose-invert max-w-[80%] rounded-2xl rounded-bl-sm border border-border bg-card px-4 py-2 text-card-foreground">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      // Model output is untrusted: only http(s) links stay links.
                      a: ({ href, ...props }) => (
                        <a {...props} href={safeExternalUrl(href) ?? undefined} target="_blank" rel="noopener noreferrer" className="text-primary" />
                      ),
                    }}
                  >
                    {item.text}
                  </ReactMarkdown>
                </div>
              </div>
            )
          }
          if (item.kind === "flights") {
            const cheapestIndex = findCheapestIndex(item.flights)
            const fastestIndex = findFastestIndex(item.flights)
            // Present only for round trips (build_outbound_card returns
            // null for one-way) - reused here to label the return options'
            // price as a round-trip total rather than a plain one-way fare.
            const isRoundTrip = item.outbound !== null
            return (
              <div key={item.id} className="space-y-3">
                {item.outbound && <FlightCard flight={item.outbound} variant="outbound-summary" />}
                {item.flights.map((f, i) => (
                  <FlightCard
                    key={f.index}
                    flight={f}
                    isCheapest={i === cheapestIndex}
                    isFastest={i === fastestIndex}
                    roundTrip={isRoundTrip}
                    onShowResellers={() => handleShowResellers(f.index)}
                  />
                ))}
              </div>
            )
          }
          if (item.kind === "outbound-options") {
            const resolved = resolvedOutboundGroups.has(item.id)
            return (
              <div key={item.id} className="space-y-3">
                <p className="text-xs text-muted-foreground">
                  Pick your outbound flight - return options will be priced against it:
                </p>
                {item.options.map((f) => (
                  <FlightCard
                    key={f.index}
                    flight={f}
                    variant="outbound-option"
                    disabled={resolved}
                    onSelect={() => handleSelectOutbound(item.id, f.index)}
                  />
                ))}
              </div>
            )
          }
          if (item.kind === "reseller-options") {
            // A seller whose URL isn't a real http(s) address can't be linked to
            // safely (see lib/safeUrl.ts), so it isn't listed.
            const sellers = item.sellers.flatMap((seller) => {
              const url = safeExternalUrl(seller.url)
              return url ? [{ ...seller, url }] : []
            })
            return (
              <div key={item.id} className="overflow-hidden rounded-2xl border border-border bg-card">
                <p className="border-b border-border px-4 py-2.5 text-xs font-medium text-muted-foreground">
                  {sellers.length > 0 ? "Sellers for this flight, cheapest first:" : "No bookable sellers found for this flight."}
                </p>
                <div className="divide-y divide-border">
                  {sellers.map((seller, i) => (
                    <a
                      key={`${seller.book_with}-${i}`}
                      href={seller.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center justify-between gap-3 px-4 py-3 text-sm outline-none transition hover:bg-muted focus-visible:bg-muted"
                    >
                      <span className="flex min-w-0 items-center gap-2.5">
                        <SellerLogo name={seller.book_with} logoUrl={seller.logo} />
                        <span className="truncate text-foreground">{seller.book_with}</span>
                      </span>
                      <span className="shrink-0 font-semibold tabular-nums text-foreground">
                        {formatPrice(seller.price, item.currency)}
                      </span>
                    </a>
                  ))}
                </div>
              </div>
            )
          }
          return (
            <p
              key={item.id}
              className={`text-center text-xs ${item.tone === "error" ? "text-destructive" : "text-muted-foreground"}`}
            >
              {item.text}
            </p>
          )
        })}
        {/* Only while nothing's visibly arrived yet - once real text starts
            streaming in above, the growing bubble itself is the feedback.
            Covers the whole wait uniformly (including a silent
            search_flights call, which produces no text deltas of its own
            until the model's post-search reply) since the frontend has no
            way to distinguish "thinking" from "waiting on a tool call". */}
        {pending && !currentAssistantId.current && (
          <div className="flex justify-start">
            <div className="flex items-center gap-1 rounded-2xl rounded-bl-sm border border-border bg-card px-4 py-3">
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.3s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.15s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground" />
            </div>
          </div>
        )}
      </div>

      {/* Only while there's a draft to attach the phrase to - preferences
          are never applied automatically (see backend/agent.py), so this
          is the one deliberate opt-in per message, not a standing toggle. */}
      {trimmedInput && (
        <div className="mx-4 mb-2 flex justify-start sm:mx-8">
          <button
            type="button"
            onClick={toggleApplyPreferences}
            className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium outline-none transition focus-visible:ring-3 focus-visible:ring-ring/50 ${
              preferencesApplied
                ? "border-primary/30 bg-primary/10 text-primary"
                : "border-border bg-card text-muted-foreground hover:border-primary/50 hover:text-foreground"
            }`}
          >
            <SlidersHorizontal className="h-3 w-3" />
            {preferencesApplied ? "Preferences will be applied" : "Apply my preferences"}
          </button>
        </div>
      )}

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="mx-4 mb-4 flex items-center gap-2 rounded-2xl border border-border bg-card p-2 shadow-lg transition-all has-[:focus-visible]:border-ring has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50 sm:mx-8"
      >
        {/* outline-none here since the ring above (has-[:focus-visible] on
            the form) is the visible focus indicator - the plain input has
            no border of its own to show a ring against. */}
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={!connected}
          placeholder="Ask FlyScout anything"
          className="flex-1 bg-transparent px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground"
        />
        <Button type="submit" size="icon" disabled={!connected || !input.trim()} className="rounded-xl">
          <Send className="h-4 w-4" />
        </Button>
      </form>
    </div>
  )
}
