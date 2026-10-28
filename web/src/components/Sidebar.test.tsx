import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { Route, Routes } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import type { ChatSummary } from "@/lib/api"
import { ADA, authValue, deferred, renderApp } from "@/test/utils"

import { Sidebar } from "./Sidebar"

const api = vi.hoisted(() => ({
  listChats: vi.fn(),
  deleteChat: vi.fn(),
  getPreferences: vi.fn(),
  updatePreferences: vi.fn(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }))

const CHATS: ChatSummary[] = [
  { id: "c1", title: "BOM to DEL tomorrow", updated_at: "2026-10-01T10:00:00Z" },
  { id: "c2", title: "Cheapest flights to Bangkok", updated_at: "2026-09-30T10:00:00Z" },
]

type Handlers = Partial<React.ComponentProps<typeof Sidebar>>

function mount(handlers: Handlers = {}, auth = authValue()) {
  const props = {
    onNewChat: vi.fn(),
    onSelectChat: vi.fn(),
    onClose: vi.fn(),
    activeChatId: null,
    chatsVersion: 0,
    ...handlers,
  }
  const view = renderApp(
    <Routes>
      <Route path="/dashboard" element={<Sidebar {...props} />} />
      <Route path="/login" element={<div>login page</div>} />
    </Routes>,
    { route: "/dashboard", auth },
  )
  return { ...view, props, auth }
}

beforeEach(() => {
  localStorage.clear()
  document.documentElement.classList.remove("dark")
  api.listChats.mockReset().mockResolvedValue(CHATS)
  api.deleteChat.mockReset().mockResolvedValue(undefined)
  api.getPreferences.mockReset().mockResolvedValue({
    max_stops: null,
    preferred_cabin: null,
    preferred_airlines: [],
    avoided_airlines: [],
    max_price: null,
    notes: null,
  })
  api.updatePreferences.mockReset()
})

describe("the chat list", () => {
  it("lists past chats, newest first as the server sends them", async () => {
    mount()
    const nav = await screen.findByRole("navigation", { name: "Past chats" })
    expect(nav).toHaveTextContent("BOM to DEL tomorrow")
    expect(nav).toHaveTextContent("Cheapest flights to Bangkok")
  })

  it("says so when there are none", async () => {
    api.listChats.mockResolvedValue([])
    mount()
    expect(await screen.findByText("No past searches yet.")).toBeInTheDocument()
  })

  it("quietly shows the empty state if the list can't be loaded (New chat must still work)", async () => {
    api.listChats.mockRejectedValue(new Error("500"))
    const { props } = mount()
    expect(await screen.findByText("No past searches yet.")).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole("button", { name: /new chat/i }))
    expect(props.onNewChat).toHaveBeenCalled()
  })

  it("refetches whenever the parent bumps chatsVersion (a chat was just created)", async () => {
    const { rerender, props } = mount()
    await screen.findByText("BOM to DEL tomorrow")
    expect(api.listChats).toHaveBeenCalledTimes(1)
    api.listChats.mockResolvedValue([{ id: "c3", title: "Brand new chat", updated_at: "2026-10-02T10:00:00Z" }, ...CHATS])
    rerender(
      <Routes>
        <Route path="/dashboard" element={<Sidebar {...props} chatsVersion={1} />} />
      </Routes>,
    )
    expect(await screen.findByText("Brand new chat")).toBeInTheDocument()
    expect(api.listChats).toHaveBeenCalledTimes(2)
  })

  it("selecting a chat reports its id", async () => {
    const { props } = mount()
    await userEvent.setup().click(await screen.findByRole("button", { name: "Cheapest flights to Bangkok" }))
    expect(props.onSelectChat).toHaveBeenCalledWith("c2")
  })

  it("highlights the open chat", async () => {
    mount({ activeChatId: "c2" })
    const open = (await screen.findByRole("button", { name: "Cheapest flights to Bangkok" })).closest("div")!
    const other = screen.getByRole("button", { name: "BOM to DEL tomorrow" }).closest("div")!
    expect(open).toHaveClass("bg-muted")
    expect(other).not.toHaveClass("bg-muted")
  })

  it("New chat reports it", async () => {
    const { props } = mount()
    await userEvent.setup().click(screen.getByRole("button", { name: /new chat/i }))
    expect(props.onNewChat).toHaveBeenCalledTimes(1)
  })
})

describe("deleting a chat", () => {
  it("removes it at once, calls the server, and does NOT also select it", async () => {
    const { props } = mount()
    await screen.findByText("BOM to DEL tomorrow")
    await userEvent.setup().click(screen.getByRole("button", { name: 'Delete "BOM to DEL tomorrow"' }))
    expect(screen.queryByText("BOM to DEL tomorrow")).not.toBeInTheDocument()
    expect(api.deleteChat).toHaveBeenCalledWith("c1")
    expect(props.onSelectChat).not.toHaveBeenCalled() // the click was on the trash can, not the row underneath
    expect(props.onNewChat).not.toHaveBeenCalled() // it wasn't the open chat
  })

  it("deleting the OPEN chat drops you into a new one", async () => {
    const { props } = mount({ activeChatId: "c1" })
    await screen.findByText("BOM to DEL tomorrow")
    await userEvent.setup().click(screen.getByRole("button", { name: 'Delete "BOM to DEL tomorrow"' }))
    await waitFor(() => expect(props.onNewChat).toHaveBeenCalledTimes(1))
  })

  it("is optimistic: the row is gone before the server answers", async () => {
    const pending = deferred()
    api.deleteChat.mockReturnValue(pending.promise)
    mount()
    await screen.findByText("BOM to DEL tomorrow")
    await userEvent.setup().click(screen.getByRole("button", { name: 'Delete "BOM to DEL tomorrow"' }))
    expect(screen.queryByText("BOM to DEL tomorrow")).not.toBeInTheDocument()
    await act(async () => pending.resolve())
  })

  it("puts the chat back (by refetching) when the server refuses, and stays on the open chat", async () => {
    api.deleteChat.mockRejectedValue(new Error("500"))
    const { props } = mount({ activeChatId: "c1" })
    await screen.findByText("BOM to DEL tomorrow")
    await userEvent.setup().click(screen.getByRole("button", { name: 'Delete "BOM to DEL tomorrow"' }))
    expect(await screen.findByText("BOM to DEL tomorrow")).toBeInTheDocument()
    expect(props.onNewChat).not.toHaveBeenCalled() // the chat still exists, so don't navigate away from it
  })
})

describe("the account area", () => {
  it("shows the user's name, email and initials", async () => {
    mount()
    expect(screen.getByText(ADA.name)).toBeInTheDocument()
    expect(screen.getByText(ADA.email)).toBeInTheDocument()
    expect(screen.getByText("AL")).toBeInTheDocument()
  })

  it("uses a single initial for a one-word name, and none of the account area when signed out", () => {
    const { unmount } = mount({}, authValue({ user: { ...ADA, name: "Prince" } }))
    expect(screen.getByText("P")).toBeInTheDocument()
    unmount()
    mount({}, authValue({ user: null }))
    expect(screen.queryByTitle("Edit profile")).not.toBeInTheDocument()
  })

  it("Sign out logs out and goes to the login page", async () => {
    const { auth } = mount()
    await userEvent.setup().click(screen.getByRole("button", { name: /sign out/i }))
    expect(auth.logout).toHaveBeenCalledTimes(1)
    expect(await screen.findByText("login page")).toBeInTheDocument()
  })

  it("opens the Edit profile dialog from the user row", async () => {
    mount()
    await userEvent.setup().click(screen.getByTitle("Edit profile"))
    expect(await screen.findByRole("dialog")).toHaveTextContent("Edit profile")
  })

  it("opens the Travel preferences dialog", async () => {
    mount()
    await userEvent.setup().click(screen.getByRole("button", { name: "Preferences" }))
    expect(await screen.findByRole("dialog")).toHaveTextContent("Travel preferences")
  })
})

describe("the theme", () => {
  it("starts light, and the button names the mode you'd switch TO", () => {
    mount()
    expect(screen.getByRole("button", { name: "Dark theme" })).toBeInTheDocument()
    expect(document.documentElement).not.toHaveClass("dark")
  })

  it("toggling applies the dark class, remembers the choice, and flips the label", async () => {
    mount()
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: "Dark theme" }))
    expect(document.documentElement).toHaveClass("dark")
    expect(localStorage.getItem("flyscout.theme")).toBe("dark")
    await user.click(screen.getByRole("button", { name: "Light theme" }))
    expect(document.documentElement).not.toHaveClass("dark")
    expect(localStorage.getItem("flyscout.theme")).toBe("light")
  })

  it("applies the stored theme when it mounts", () => {
    localStorage.setItem("flyscout.theme", "dark")
    mount()
    expect(document.documentElement).toHaveClass("dark")
    expect(screen.getByRole("button", { name: "Light theme" })).toBeInTheDocument()
  })
})

describe("closing", () => {
  it("Escape closes the drawer", async () => {
    const { props } = mount()
    await userEvent.setup().keyboard("{Escape}")
    expect(props.onClose).toHaveBeenCalledTimes(1)
  })

  it("other keys don't, and with no onClose there's nothing to close", async () => {
    const { props } = mount()
    await userEvent.setup().keyboard("a")
    expect(props.onClose).not.toHaveBeenCalled()
    const { unmount } = mount({ onClose: undefined })
    unmount()
  })

  it("stops listening for Escape once unmounted", async () => {
    const { props, unmount } = mount()
    unmount()
    await userEvent.setup().keyboard("{Escape}")
    expect(props.onClose).not.toHaveBeenCalled()
  })
})
