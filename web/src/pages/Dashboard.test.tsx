import { act, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { Route, Routes, useLocation, useNavigate, useNavigationType } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { RouteInfo } from "@/lib/flights"
import { renderApp } from "@/test/utils"

import Dashboard from "./Dashboard"

// ChatPanel and Sidebar are stubbed so this file tests Dashboard's own job:
// deciding WHEN the chat panel is torn down and remounted. (Getting that wrong
// once killed the live WebSocket mid-reply - see the comment in Dashboard.tsx.)

type PanelProps = {
  chatId: string | null
  onRouteUpdate?: (route: RouteInfo | null) => void
  onChatMeta?: (chat: { id: string; title: string }) => void
}
type SidebarProps = {
  activeChatId: string | null
  chatsVersion: number
  onNewChat: () => void
  onSelectChat: (id: string) => void
  onClose?: () => void
}

const probe = vi.hoisted(() => ({ mounts: 0, unmounts: 0, mountedWith: [] as Array<string | null>, panel: null as unknown, sidebar: null as unknown }))
const latestPanel = () => probe.panel as PanelProps

vi.mock("@/components/ChatPanel", async () => {
  const { useEffect } = await import("react")
  return {
    ChatPanel: (props: PanelProps) => {
      useEffect(() => {
        probe.panel = props
      })
      useEffect(() => {
        probe.mounts++
        probe.mountedWith.push(props.chatId) // the chat each fresh panel was OPENED with
        return () => {
          probe.unmounts++
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps -- mount/unmount only: this records each FRESH panel
      }, [])
      return <div data-testid="panel">{props.chatId ?? "new"}</div>
    },
  }
})

vi.mock("@/components/Sidebar", async () => {
  const { useEffect } = await import("react")
  return {
    Sidebar: (props: SidebarProps) => {
      useEffect(() => {
        probe.sidebar = props
      })
      return (
        <nav data-testid="sidebar">
          <span data-testid="active">{props.activeChatId ?? "none"}</span>
          <span data-testid="version">{props.chatsVersion}</span>
          <button onClick={props.onNewChat}>new chat</button>
          <button onClick={() => props.onSelectChat("chat-2")}>open chat-2</button>
          <button onClick={() => props.onSelectChat("chat-1")}>open chat-1</button>
        </nav>
      )
    },
  }
})

function Where() {
  const navigate = useNavigate()
  return (
    <>
      <div data-testid="path" data-nav={useNavigationType()}>
        {useLocation().pathname}
      </div>
      {/* Stands in for the browser's Back button, a pasted link, or any other move Dashboard didn't make itself. */}
      <button onClick={() => navigate("/dashboard/chat-9")}>external: chat-9</button>
      <button onClick={() => navigate("/dashboard")}>external: blank</button>
    </>
  )
}

function mount(route = "/dashboard") {
  return renderApp(
    <>
      <Where />
      <Routes>
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/dashboard/:chatId" element={<Dashboard />} />
      </Routes>
    </>,
    { route },
  )
}

const path = () => screen.getByTestId("path").textContent
const setWidth = (px: number) => Object.defineProperty(window, "innerWidth", { value: px, configurable: true, writable: true })

beforeEach(() => {
  probe.mounts = 0
  probe.unmounts = 0
  probe.mountedWith = []
  setWidth(1024)
})
afterEach(() => setWidth(1024))

describe("which chat is shown", () => {
  it("a bare /dashboard is a brand-new chat", () => {
    mount("/dashboard")
    expect(screen.getByTestId("panel")).toHaveTextContent("new")
    expect(screen.getByTestId("active")).toHaveTextContent("none")
  })

  it("/dashboard/<id> opens that chat and highlights it in the sidebar", () => {
    mount("/dashboard/chat-1")
    expect(screen.getByTestId("panel")).toHaveTextContent("chat-1")
    expect(screen.getByTestId("active")).toHaveTextContent("chat-1")
  })
})

describe("remounting the chat panel (and so reopening its WebSocket)", () => {
  it("a new chat learning its own id updates the URL WITHOUT remounting - the live reply must survive", async () => {
    mount("/dashboard")
    expect(probe.mounts).toBe(1)

    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "BOM to DEL" }))

    expect(path()).toBe("/dashboard/new-abc")
    expect(probe.mounts).toBe(1)
    expect(probe.unmounts).toBe(0) // not torn down mid-response
    expect(screen.getByTestId("active")).toHaveTextContent("new-abc")
  })

  it("announcing an id refreshes the sidebar's chat list", () => {
    mount("/dashboard")
    expect(screen.getByTestId("version")).toHaveTextContent("0")
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    expect(screen.getByTestId("version")).toHaveTextContent("1")
  })

  it("replaces the history entry, so Back doesn't land on the pre-assignment URL", () => {
    mount("/dashboard")
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    expect(screen.getByTestId("path")).toHaveAttribute("data-nav", "REPLACE")
  })

  it("a resumed chat echoing its own id changes nothing - no remount, no navigation", () => {
    mount("/dashboard/chat-1")
    act(() => latestPanel().onChatMeta!({ id: "chat-1", title: "T" }))
    expect(probe.mounts).toBe(1)
    expect(probe.unmounts).toBe(0)
    expect(screen.getByTestId("path")).toHaveAttribute("data-nav", "POP") // still the initial entry
  })

  it("resuming an existing chat doesn't rewrite the URL it's already on", () => {
    mount("/dashboard/chat-1")
    act(() => latestPanel().onChatMeta!({ id: "chat-1", title: "T" }))
    expect(path()).toBe("/dashboard/chat-1")
    expect(probe.unmounts).toBe(0)
  })

  it("picking a DIFFERENT chat in the sidebar remounts the panel for it", async () => {
    mount("/dashboard/chat-1")
    await userEvent.setup().click(screen.getByText("open chat-2"))
    expect(path()).toBe("/dashboard/chat-2")
    expect(screen.getByTestId("panel")).toHaveTextContent("chat-2")
    expect(probe.mounts).toBe(2)
    expect(probe.unmounts).toBe(1)
  })

  it("re-picking the chat that's already open does nothing", async () => {
    mount("/dashboard/chat-1")
    await userEvent.setup().click(screen.getByText("open chat-1"))
    expect(probe.mounts).toBe(1)
    expect(path()).toBe("/dashboard/chat-1")
  })

  it("picking a different chat after a self-announced one DOES remount (the announcement isn't sticky)", async () => {
    mount("/dashboard")
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    await userEvent.setup().click(screen.getByText("open chat-2"))
    expect(screen.getByTestId("panel")).toHaveTextContent("chat-2")
    expect(probe.mounts).toBe(2)
  })

  it("New chat goes to /dashboard and starts a fresh panel, every time", async () => {
    mount("/dashboard/chat-1")
    const user = userEvent.setup()
    await user.click(screen.getByText("new chat"))
    expect(path()).toBe("/dashboard")
    expect(screen.getByTestId("panel")).toHaveTextContent("new")
    expect(probe.mounts).toBe(2)

    await user.click(screen.getByText("new chat")) // two blank chats look identical in the URL, but must be separate
    expect(probe.mounts).toBe(3)
  })
})

describe("each remount opens the RIGHT chat (never a stale one)", () => {
  it("opening another chat after a self-announced one mounts once, straight into the new chat", async () => {
    mount("/dashboard")
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    await userEvent.setup().click(screen.getByText("open chat-2"))
    // No intermediate panel for "new-abc" (which would re-fetch its history and open a socket just to be thrown away).
    expect(probe.mountedWith).toEqual([null, "chat-2"])
  })

  it("New chat from an open chat mounts a blank panel, not the old chat again", async () => {
    mount("/dashboard/chat-1")
    await userEvent.setup().click(screen.getByText("new chat"))
    expect(probe.mountedWith).toEqual(["chat-1", null])
  })

  it("New chat after a self-announced chat mounts exactly one blank panel", async () => {
    mount("/dashboard")
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    await userEvent.setup().click(screen.getByText("new chat"))
    expect(probe.mountedWith).toEqual([null, null])
    expect(probe.mounts).toBe(2)
  })

  it("re-opening a chat that was announced earlier still gives it a fresh panel", async () => {
    mount("/dashboard")
    const user = userEvent.setup()
    act(() => latestPanel().onChatMeta!({ id: "chat-1", title: "T" })) // announced, so the panel keeps its key...
    await user.click(screen.getByText("open chat-2"))
    await user.click(screen.getByText("open chat-1")) // ...but coming BACK to it later must load it afresh
    expect(probe.mountedWith).toEqual([null, "chat-2", "chat-1"])
  })
})

describe("moves Dashboard didn't make itself (Back/Forward, a pasted link)", () => {
  it("opens the chat the URL now names, in a fresh panel", async () => {
    mount("/dashboard/chat-1")
    await userEvent.setup().click(screen.getByText("external: chat-9"))
    expect(screen.getByTestId("panel")).toHaveTextContent("chat-9")
    expect(probe.mountedWith).toEqual(["chat-1", "chat-9"])
    expect(screen.getByTestId("active")).toHaveTextContent("chat-9")
  })

  it("going back to the blank page starts a fresh blank chat", async () => {
    mount("/dashboard/chat-1")
    await userEvent.setup().click(screen.getByText("external: blank"))
    expect(screen.getByTestId("panel")).toHaveTextContent("new")
    expect(probe.mountedWith).toEqual(["chat-1", null])
  })

  it("clears the previous chat's route from the header", async () => {
    mount("/dashboard/chat-1")
    act(() => latestPanel().onRouteUpdate!({ origin: "BOM", destination: "DEL", count: 2, isRoundTrip: false }))
    await userEvent.setup().click(screen.getByText("external: chat-9"))
    expect(screen.queryByText("BOM")).not.toBeInTheDocument()
  })

  it("a self-announced chat followed by Back to an older chat opens the older one", async () => {
    mount("/dashboard/chat-1")
    const user = userEvent.setup()
    await user.click(screen.getByText("new chat"))
    act(() => latestPanel().onChatMeta!({ id: "new-abc", title: "T" }))
    await user.click(screen.getByText("external: chat-9"))
    expect(probe.mountedWith).toEqual(["chat-1", null, "chat-9"])
  })
})

describe("the header", () => {
  it("shows the route once a search lands, and puts it in the tab title", () => {
    mount("/dashboard")
    expect(screen.getByText("Flight search")).toBeInTheDocument() // before any search
    act(() => latestPanel().onRouteUpdate!({ origin: "BOM", destination: "DEL", count: 3, isRoundTrip: true }))
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("BOM → DEL")
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Round trip · 3 options")
    expect(document.title).toBe("BOM → DEL - FlyScout")
  })

  it("singular wording for one option, one-way for one-way", () => {
    mount("/dashboard")
    act(() => latestPanel().onRouteUpdate!({ origin: "BOM", destination: "DEL", count: 1, isRoundTrip: false }))
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("One-way · 1 option")
    expect(screen.getByRole("heading", { level: 1 })).not.toHaveTextContent("options")
  })

  it("switching chats clears the previous chat's route", async () => {
    mount("/dashboard/chat-1")
    act(() => latestPanel().onRouteUpdate!({ origin: "BOM", destination: "DEL", count: 2, isRoundTrip: false }))
    await userEvent.setup().click(screen.getByText("open chat-2"))
    expect(screen.queryByText("BOM")).not.toBeInTheDocument()
    expect(document.title).toBe("Flight search - FlyScout")
  })
})

describe("the sidebar", () => {
  it("starts open on a wide screen and the toggle collapses and reopens it", async () => {
    mount()
    const user = userEvent.setup()
    expect(screen.getByTestId("sidebar")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Collapse sidebar" }))
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Expand sidebar" }))
    expect(screen.getByTestId("sidebar")).toBeInTheDocument()
  })

  it("starts closed on a phone-width screen", () => {
    setWidth(500)
    mount()
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument()
  })

  it("tapping the dimmed backdrop closes it, and the sidebar can close itself", async () => {
    mount()
    const user = userEvent.setup()
    const backdrop = document.querySelector('[aria-hidden="true"].fixed.inset-0') as HTMLElement
    await user.click(backdrop)
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Expand sidebar" }))
    act(() => (probe.sidebar as SidebarProps).onClose!())
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument()
  })
})
