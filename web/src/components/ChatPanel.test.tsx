import { act, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { AuthContext, type AuthContextValue } from "@/lib/auth-context"
import type { FlightCardData } from "@/lib/flights"

import { ChatPanel } from "./ChatPanel"

// --- fakes ----------------------------------------------------------------------

class FakeWebSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static CLOSED = 3
  static instances: FakeWebSocket[] = []

  url: string
  readyState = FakeWebSocket.CONNECTING
  sent: string[] = []
  onopen: (() => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }
  // --- test controls ---
  serverOpen() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }
  serverSend(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
}

const api = vi.hoisted(() => ({
  getWsTicket: vi.fn(),
  getChatMessages: vi.fn(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }))

const auth: AuthContextValue = {
  user: { id: "u-1", name: "Ada Lovelace", email: "ada@example.com" },
  token: "jwt-token",
  login: vi.fn(),
  register: vi.fn(),
  updateName: vi.fn(),
  logout: vi.fn(),
  logoutAll: vi.fn(),
  refreshUser: vi.fn(),
  deleteAccount: vi.fn(),
  changePassword: vi.fn(),
}

function flightCard(overrides: Partial<FlightCardData> = {}): FlightCardData {
  return {
    index: 1,
    airline: "IndiGo",
    airline_logo: null,
    flight_number: "6E 204",
    departure_code: "BOM",
    departure_time: "2026-09-04 06:15",
    arrival_code: "DEL",
    arrival_time: "2026-09-04 08:25",
    duration_minutes: 130,
    stops: 0,
    price: 9850,
    currency: "INR",
    booking_url: "https://vendor.example/book",
    book_with: "IndiGo",
    ...overrides,
  }
}

type Props = Partial<React.ComponentProps<typeof ChatPanel>>

function renderPanel(props: Props = {}) {
  const ui = (p: Props) => (
    <AuthContext.Provider value={auth}>
      <ChatPanel chatId={null} {...p} />
    </AuthContext.Provider>
  )
  const view = render(ui(props))
  return { ...view, rerenderWith: (next: Props) => view.rerender(ui(next)) }
}

/** The Nth socket the panel has opened, once it exists. */
async function socket(n = 0): Promise<FakeWebSocket> {
  await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(n))
  return FakeWebSocket.instances[n]
}

async function openedSocket(n = 0) {
  const ws = await socket(n)
  act(() => ws.serverOpen())
  return ws
}

const input = () => screen.getByPlaceholderText("Ask FlyScout anything")

beforeEach(() => {
  FakeWebSocket.instances = []
  vi.stubGlobal("WebSocket", FakeWebSocket)
  let n = 0
  api.getWsTicket.mockReset().mockImplementation(async () => `ticket-${++n}`)
  api.getChatMessages.mockReset().mockResolvedValue([])
})

afterEach(() => {
  vi.useRealTimers()
})

// --- connecting ---------------------------------------------------------------

describe("connecting", () => {
  it("asks for a single-use ticket and opens the socket with it - never the JWT", async () => {
    renderPanel()
    const ws = await socket()
    const url = new URL(ws.url)
    expect(url.pathname).toBe("/api/ws/chat")
    expect(url.searchParams.get("ticket")).toBe("ticket-1")
    expect(ws.url).not.toContain("jwt-token")
    expect(url.searchParams.has("token")).toBe(false)
    expect(url.searchParams.has("chat_id")).toBe(false) // brand-new chat
  })

  it("resumes an existing chat by passing its id", async () => {
    renderPanel({ chatId: "chat-42" })
    expect(new URL((await socket()).url).searchParams.get("chat_id")).toBe("chat-42")
  })

  it("greets the user by first name and offers example prompts until there is history", async () => {
    renderPanel()
    expect(await screen.findByText(/Where are we flying, Ada\?/)).toBeInTheDocument()
    expect(screen.getByText("Find one-way flights BOM to DEL tomorrow")).toBeInTheDocument()
  })

  it("won't send while the socket isn't open yet", async () => {
    renderPanel()
    const ws = await socket()
    const user = userEvent.setup()
    await user.type(input(), "hello{Enter}")
    expect(ws.sent).toEqual([])
    expect(screen.queryByText("hello")).not.toBeInTheDocument()
  })
})

// --- sending and streaming -------------------------------------------------------

describe("conversation", () => {
  it("sends the trimmed message, shows it, and shows the typing indicator while waiting", async () => {
    renderPanel()
    const ws = await openedSocket()
    const user = userEvent.setup()
    await user.type(input(), "  flights to Delhi  {Enter}")

    expect(ws.sent).toEqual(["flights to Delhi"])
    expect(screen.getByText("flights to Delhi")).toBeInTheDocument()
    expect(input()).toHaveValue("")
    expect(document.querySelectorAll(".animate-bounce")).toHaveLength(3) // three bouncing dots
  })

  it("ignores blank messages", async () => {
    renderPanel()
    const ws = await openedSocket()
    const user = userEvent.setup()
    await user.type(input(), "   {Enter}")
    expect(ws.sent).toEqual([])
  })

  it("streams text deltas into ONE assistant bubble and stops 'thinking' on done", async () => {
    renderPanel()
    const ws = await openedSocket()
    await userEvent.setup().type(input(), "hi{Enter}")

    act(() => ws.serverSend({ type: "text", text: "Hel" }))
    act(() => ws.serverSend({ type: "text", text: "lo there" }))
    expect(screen.getAllByText("Hello there")).toHaveLength(1)
    expect(document.querySelectorAll(".animate-bounce")).toHaveLength(0) // text arrived: the growing bubble is the feedback

    act(() => ws.serverSend({ type: "done" }))
    expect(document.querySelectorAll(".animate-bounce")).toHaveLength(0)
  })

  it("starts a NEW assistant bubble for the next turn", async () => {
    renderPanel()
    const ws = await openedSocket()
    const user = userEvent.setup()
    await user.type(input(), "one{Enter}")
    act(() => ws.serverSend({ type: "text", text: "First answer" }))
    act(() => ws.serverSend({ type: "done" }))
    await user.type(input(), "two{Enter}")
    act(() => ws.serverSend({ type: "text", text: "Second answer" }))
    expect(screen.getByText("First answer")).toBeInTheDocument()
    expect(screen.getByText("Second answer")).toBeInTheDocument()
  })

  it("an error message becomes a notice and ends the wait", async () => {
    renderPanel()
    const ws = await openedSocket()
    await userEvent.setup().type(input(), "hi{Enter}")
    act(() => ws.serverSend({ type: "error", text: "You're sending messages too quickly - please wait 53 seconds." }))
    expect(screen.getByText(/sending messages too quickly/)).toBeInTheDocument()
    expect(document.querySelectorAll(".animate-bounce")).toHaveLength(0)
  })

  it("renders flight cards and reports the route", async () => {
    const onRouteUpdate = vi.fn()
    renderPanel({ onRouteUpdate })
    const ws = await openedSocket()
    act(() => ws.serverSend({ type: "flights", outbound: null, flights: [flightCard(), flightCard({ index: 2, price: 7200, airline: "Vistara" })] }))
    expect(screen.getByText("₹9850")).toBeInTheDocument()
    expect(screen.getByText("₹7200")).toBeInTheDocument()
    expect(onRouteUpdate).toHaveBeenCalledWith({ origin: "BOM", destination: "DEL", count: 2, isRoundTrip: false })
  })

  it("renders seller comparisons cheapest-first as links", async () => {
    renderPanel()
    const ws = await openedSocket()
    act(() =>
      ws.serverSend({
        type: "reseller_options",
        index: 1,
        currency: "INR",
        sellers: [
          { book_with: "Cleartrip", price: 9500, url: "https://cleartrip.example/x", logo: null },
          { book_with: "IndiGo", price: 9850, url: "https://goindigo.example/y", logo: null },
        ],
      }),
    )
    const links = screen.getAllByRole("link")
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://cleartrip.example/x", "https://goindigo.example/y"])
    expect(links[0]).toHaveAttribute("target", "_blank")
    expect(links[0]).toHaveAttribute("rel", expect.stringContaining("noopener"))
    expect(within(links[0]).getByText("₹9500")).toBeInTheDocument()
  })
})

// --- round trips --------------------------------------------------------------

describe("round-trip outbound selection", () => {
  it("Select sends the exact structured message and locks the rest of that group", async () => {
    renderPanel()
    const ws = await openedSocket()
    act(() =>
      ws.serverSend({
        type: "outbound_options",
        options: [flightCard({ index: 1 }), flightCard({ index: 2, airline: "Vistara", price: null })],
      }),
    )
    const buttons = screen.getAllByRole("button", { name: /select/i })
    expect(buttons).toHaveLength(2)

    await userEvent.setup().click(buttons[1])
    expect(ws.sent).toEqual(["Use outbound option 2 for this round trip."])
    for (const b of screen.getAllByRole("button", { name: /select/i })) expect(b).toBeDisabled() // no double-pick
  })
})

// --- parent callbacks ---------------------------------------------------------------

describe("callbacks", () => {
  it("chat_meta reports the new chat id and title", async () => {
    const onChatMeta = vi.fn()
    renderPanel({ onChatMeta })
    const ws = await openedSocket()
    act(() => ws.serverSend({ type: "chat_meta", chat_id: "chat-7", title: "Trip to Delhi" }))
    expect(onChatMeta).toHaveBeenCalledWith({ id: "chat-7", title: "Trip to Delhi" })
  })

  it("always calls the LATEST callbacks without reconnecting when the parent re-renders", async () => {
    const first = { onChatMeta: vi.fn(), onRouteUpdate: vi.fn() }
    const latest = { onChatMeta: vi.fn(), onRouteUpdate: vi.fn() }
    const { rerenderWith } = renderPanel(first)
    const ws = await openedSocket()

    rerenderWith(latest) // a parent re-render hands down new function identities
    expect(FakeWebSocket.instances).toHaveLength(1) // ...which must not tear down the socket
    expect(api.getWsTicket).toHaveBeenCalledTimes(1)

    act(() => ws.serverSend({ type: "chat_meta", chat_id: "c1", title: "T" }))
    act(() => ws.serverSend({ type: "flights", outbound: null, flights: [flightCard()] }))
    expect(latest.onChatMeta).toHaveBeenCalledTimes(1)
    expect(latest.onRouteUpdate).toHaveBeenCalledTimes(1)
    expect(first.onChatMeta).not.toHaveBeenCalled() // no stale callbacks
    expect(first.onRouteUpdate).not.toHaveBeenCalled()
  })
})

// --- preferences chip ---------------------------------------------------------------

describe("apply-preferences chip", () => {
  const PHRASE = "Apply my saved preferences to this search."

  it("only appears once there is a draft, toggles the exact phrase, and is never sent on its own", async () => {
    renderPanel()
    const ws = await openedSocket()
    const user = userEvent.setup()
    expect(screen.queryByRole("button", { name: /apply my preferences/i })).not.toBeInTheDocument()

    await user.type(input(), "BOM to DEL")
    await user.click(screen.getByRole("button", { name: /apply my preferences/i }))
    expect(input()).toHaveValue(`BOM to DEL ${PHRASE}`)
    expect(ws.sent).toEqual([]) // appended to the draft; the user still sends it

    await user.click(screen.getByRole("button", { name: /preferences will be applied/i }))
    expect(input()).toHaveValue("BOM to DEL") // toggles off again
  })
})

// --- reconnecting -------------------------------------------------------------------

describe("reconnecting", () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  async function flush(ms = 0) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }

  it("a dropped socket reconnects with a fresh ticket, with backoff that resets after a success", async () => {
    renderPanel()
    await flush()
    act(() => FakeWebSocket.instances[0].serverOpen())
    expect(api.getWsTicket).toHaveBeenCalledTimes(1)

    // Drop #1 -> retried after 1.5s with a NEW ticket.
    act(() => FakeWebSocket.instances[0].close())
    await flush(1499)
    expect(FakeWebSocket.instances).toHaveLength(1)
    await flush(1)
    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(new URL(FakeWebSocket.instances[1].url).searchParams.get("ticket")).toBe("ticket-2")

    // It never opens (e.g. rejected): drop again -> the wait doubles to 3s, then 6s.
    act(() => FakeWebSocket.instances[1].close())
    await flush(2999)
    expect(FakeWebSocket.instances).toHaveLength(2)
    await flush(1)
    expect(FakeWebSocket.instances).toHaveLength(3)
    act(() => FakeWebSocket.instances[2].close())
    await flush(5999)
    expect(FakeWebSocket.instances).toHaveLength(3)
    await flush(1)
    expect(FakeWebSocket.instances).toHaveLength(4)

    // A successful open resets the backoff to the base delay.
    act(() => FakeWebSocket.instances[3].serverOpen())
    act(() => FakeWebSocket.instances[3].close())
    await flush(1500)
    expect(FakeWebSocket.instances).toHaveLength(5)
  })

  it("backoff is capped at 30 seconds", async () => {
    renderPanel()
    await flush()
    for (let i = 0; i < 8; i++) {
      act(() => FakeWebSocket.instances.at(-1)!.close())
      await flush(30_000) // enough for any capped delay
    }
    const before = FakeWebSocket.instances.length
    act(() => FakeWebSocket.instances.at(-1)!.close())
    await flush(29_999)
    expect(FakeWebSocket.instances).toHaveLength(before)
    await flush(1)
    expect(FakeWebSocket.instances).toHaveLength(before + 1)
  })

  it("a failing ticket request is retried with backoff too, without opening a socket", async () => {
    api.getWsTicket.mockReset().mockRejectedValueOnce(new Error("429")).mockRejectedValueOnce(new Error("429")).mockResolvedValue("ticket-ok")
    renderPanel()
    await flush()
    expect(FakeWebSocket.instances).toHaveLength(0)
    await flush(1500) // retry 1 fails -> next wait 3s
    expect(api.getWsTicket).toHaveBeenCalledTimes(2)
    await flush(2999)
    expect(api.getWsTicket).toHaveBeenCalledTimes(2)
    await flush(1)
    expect(api.getWsTicket).toHaveBeenCalledTimes(3)
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(new URL(FakeWebSocket.instances[0].url).searchParams.get("ticket")).toBe("ticket-ok")
  })

  it("reconnects into the SAME chat once the backend has assigned an id", async () => {
    renderPanel()
    await flush()
    act(() => FakeWebSocket.instances[0].serverOpen())
    act(() => FakeWebSocket.instances[0].serverSend({ type: "chat_meta", chat_id: "chat-9", title: "T" }))
    act(() => FakeWebSocket.instances[0].close())
    await flush(1500)
    expect(new URL(FakeWebSocket.instances[1].url).searchParams.get("chat_id")).toBe("chat-9")
  })

  it("stops retrying after unmount", async () => {
    const { unmount } = renderPanel()
    await flush()
    act(() => FakeWebSocket.instances[0].serverOpen())
    act(() => FakeWebSocket.instances[0].close())
    unmount()
    await flush(60_000)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })
})

// --- history ------------------------------------------------------------------------

describe("resuming a chat", () => {
  it("shows the stored transcript (display only) and reports the route", async () => {
    api.getChatMessages.mockResolvedValue([
      { kind: "user", text: "BOM to DEL tomorrow", payload: null, tone: null },
      { kind: "assistant", text: "Here are the options.", payload: null, tone: null },
      { kind: "flights", text: null, payload: { outbound: null, flights: [flightCard({ price: 4321 })] }, tone: null },
      { kind: "notice", text: "Something went wrong on the server.", payload: null, tone: "error" },
    ])
    const onRouteUpdate = vi.fn()
    renderPanel({ chatId: "chat-1", onRouteUpdate })

    expect(await screen.findByText("BOM to DEL tomorrow")).toBeInTheDocument()
    expect(screen.getByText("Here are the options.")).toBeInTheDocument()
    expect(screen.getByText("₹4321")).toBeInTheDocument()
    expect(screen.getByText("Something went wrong on the server.")).toHaveClass("text-destructive")
    expect(api.getChatMessages).toHaveBeenCalledWith("chat-1")
    expect(onRouteUpdate).toHaveBeenCalledWith({ origin: "BOM", destination: "DEL", count: 1, isRoundTrip: false })
    expect(screen.queryByText(/Where are we flying/)).not.toBeInTheDocument() // no empty-state over real history
  })

  it("tells the user when history can't be loaded", async () => {
    api.getChatMessages.mockRejectedValue(new Error("500"))
    renderPanel({ chatId: "chat-1" })
    expect(await screen.findByText("Couldn't load this chat's history.")).toBeInTheDocument()
  })

  it("does not fetch history for a brand-new chat", async () => {
    renderPanel()
    await socket()
    expect(api.getChatMessages).not.toHaveBeenCalled()
  })
})


// --- links are only ever real http(s) addresses ------------------------------------------------


describe("link safety", () => {
  it("lists only sellers with a real web URL, and says so when none qualify", async () => {
    renderPanel()
    const ws = await openedSocket()
    act(() =>
      ws.serverSend({
        type: "reseller_options",
        index: 1,
        currency: "INR",
        sellers: [
          { book_with: "Evil", price: 100, url: "javascript:alert(document.cookie)", logo: null },
          { book_with: "Fine", price: 200, url: "https://fine.example/book", logo: null },
        ],
      }),
    )
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["https://fine.example/book"])
    expect(screen.queryByText("Evil")).not.toBeInTheDocument()

    act(() =>
      ws.serverSend({
        type: "reseller_options",
        index: 2,
        currency: "INR",
        sellers: [{ book_with: "Evil", price: 1, url: "data:text/html,x", logo: null }],
      }),
    )
    expect(screen.getByText("No bookable sellers found for this flight.")).toBeInTheDocument()
  })

  it("strips javascript: links out of assistant replies (model output is untrusted)", async () => {
    renderPanel()
    const ws = await openedSocket()
    act(() =>
      ws.serverSend({
        type: "text",
        text: "[click me](javascript:alert(1)) and [data](data:text/html,x) and [fine](https://ok.example/page) and [rel](/local)",
      }),
    )
    const hrefs = Array.from(document.querySelectorAll(".prose a")).map((a) => a.getAttribute("href"))
    expect(hrefs).toEqual([null, null, "https://ok.example/page", null]) // only the https link kept an href
    expect(document.querySelector('.prose a[href^="javascript" i]')).toBeNull()
  })

  it("assistant links open safely in a new tab", async () => {
    renderPanel()
    const ws = await openedSocket()
    act(() => ws.serverSend({ type: "text", text: "see [the site](https://ok.example)" }))
    const link = screen.getByRole("link", { name: "the site" })
    expect(link).toHaveAttribute("target", "_blank")
    expect(link).toHaveAttribute("rel", "noopener noreferrer")
  })

  it("a stored chat with a hostile booking link can't revive it from history either", async () => {
    api.getChatMessages.mockResolvedValue([
      { kind: "flights", text: null, payload: { outbound: null, flights: [flightCard({ booking_url: "javascript:alert(1)" })] }, tone: null },
    ])
    renderPanel({ chatId: "chat-1" })
    expect(await screen.findByRole("button", { name: "Unavailable" })).toBeDisabled()
    expect(screen.queryByRole("link")).not.toBeInTheDocument()
  })
})
