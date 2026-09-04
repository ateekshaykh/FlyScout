import { useEffect, useRef, useState } from "react"
import type { FormEvent, KeyboardEvent } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { Send } from "lucide-react"

import { FlightCard } from "@/components/FlightCard"
import { Button } from "@/components/ui/button"
import { API_BASE_URL } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { deriveRoute, type FlightCardData, type RouteInfo } from "@/lib/flights"

type ChatItem =
  | { kind: "user"; id: string; text: string }
  | { kind: "assistant"; id: string; text: string }
  | { kind: "flights"; id: string; outbound: FlightCardData | null; flights: FlightCardData[] }
  | { kind: "notice"; id: string; text: string; tone: "system" | "error" }

function wsUrl(token: string): string {
  const url = new URL(API_BASE_URL)
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
  url.pathname = "/api/ws/chat"
  url.search = `?token=${encodeURIComponent(token)}`
  return url.toString()
}

let nextId = 0
const uid = () => `${Date.now()}-${nextId++}`

export function ChatPanel({ onRouteUpdate }: { onRouteUpdate?: (route: RouteInfo | null) => void }) {
  const { token } = useAuth()
  const [items, setItems] = useState<ChatItem[]>([])
  const [connected, setConnected] = useState(false)
  const [pending, setPending] = useState(false)
  const [input, setInput] = useState("")

  const wsRef = useRef<WebSocket | null>(null)
  const currentAssistantId = useRef<string | null>(null)
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const formRef = useRef<HTMLFormElement | null>(null)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    let socket: WebSocket

    function connect() {
      socket = new WebSocket(wsUrl(token!))
      wsRef.current = socket

      socket.onopen = () => setConnected(true)

      socket.onclose = () => {
        setConnected(false)
        if (!cancelled) setTimeout(connect, 1500)
      }

      socket.onerror = () => socket.close()

      socket.onmessage = (event) => {
        const data = JSON.parse(event.data) as
          | { type: "text"; text: string }
          | { type: "flights"; outbound: FlightCardData | null; flights: FlightCardData[] }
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
          onRouteUpdate?.(deriveRoute(data.flights, data.outbound))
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

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const text = input.trim()
    if (!text || wsRef.current?.readyState !== WebSocket.OPEN) return
    setItems((prev) => [...prev, { kind: "user", id: uid(), text }])
    currentAssistantId.current = null
    setPending(true)
    wsRef.current.send(text)
    setInput("")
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

  return (
    <div className="flex h-full flex-col">
      <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-6 sm:px-8">
        {items.length === 0 && (
          <p className="text-sm text-slate-400 dark:text-slate-500">
            Ask FlyScout anything, e.g. "find one-way flights BOM to DEL tomorrow".
          </p>
        )}
        {items.map((item) => {
          if (item.kind === "user") {
            return (
              <div key={item.id} className="flex justify-end">
                <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2 text-sm text-white dark:bg-white dark:text-slate-900">
                  {item.text}
                </div>
              </div>
            )
          }
          if (item.kind === "assistant") {
            return (
              <div key={item.id} className="flex justify-start">
                <div className="prose prose-sm dark:prose-invert max-w-[80%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-2 text-slate-800 dark:border-slate-800 dark:bg-slate-800 dark:text-slate-100">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      a: (props) => (
                        <a {...props} target="_blank" rel="noopener noreferrer" className="text-sky-600 dark:text-sky-400" />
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
            return (
              <div key={item.id} className="space-y-3">
                {item.outbound && <FlightCard flight={item.outbound} variant="outbound-summary" />}
                {item.flights.map((f) => (
                  <FlightCard key={f.index} flight={f} />
                ))}
              </div>
            )
          }
          return (
            <p
              key={item.id}
              className={`text-center text-xs ${item.tone === "error" ? "text-red-500" : "text-slate-400 dark:text-slate-500"}`}
            >
              {item.text}
            </p>
          )
        })}
        {pending && <p className="text-xs text-slate-400 dark:text-slate-500">FlyScout is typing…</p>}
      </div>

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="mx-4 mb-4 flex items-center gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-lg sm:mx-8 dark:border-slate-800 dark:bg-slate-900"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={!connected}
          placeholder="Ask FlyScout anything"
          className="flex-1 bg-transparent px-3 py-2 text-sm text-slate-900 outline-none placeholder:text-slate-400 dark:text-white dark:placeholder:text-slate-500"
        />
        <Button
          type="submit"
          size="icon"
          disabled={!connected || !input.trim()}
          className="rounded-xl bg-slate-900 text-white hover:bg-slate-800 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
        >
          <Send className="h-4 w-4" />
        </Button>
      </form>
    </div>
  )
}
