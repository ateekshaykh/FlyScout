import { useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import { PanelLeft } from "lucide-react"

import { ChatPanel } from "@/components/ChatPanel"
import { Sidebar } from "@/components/Sidebar"
import { Button } from "@/components/ui/button"
import { VerifyEmailBanner } from "@/components/VerifyEmailBanner"
import type { RouteInfo } from "@/lib/flights"
import { useDocumentTitle } from "@/lib/useDocumentTitle"

// Matches Tailwind's md breakpoint. Below it, the sidebar is an overlay
// drawer (hidden by default, opened on demand) rather than a permanent
// column - a fixed 240px sidebar left barely 135px for the chat itself on
// a 375px-wide phone, cutting off text mid-word.
const MOBILE_BREAKPOINT = 768

/** What the chat panel is currently showing. This - not the URL - is the
 * source of truth for the panel, because the URL always lags a click by a
 * render: deriving the panel's key from the URL made it remount for a
 * moment under the OLD chat's id (re-fetching its history, opening a
 * WebSocket) before landing on the right one. */
interface PanelState {
  /** React key: changing it remounts <ChatPanel>, closing its WebSocket and
   * opening a fresh one - the backend hands out a brand-new chat session per
   * connection, so that is what actually switching chats means server-side. */
  key: string
  /** The chat shown, or null for a blank new one. */
  chatId: string | null
  /** How many blank "new chat" panels there have been - two blank chats look
   * identical in the URL, so this is what gives them different keys. */
  newCount: number
  /** Set when we've asked the router to move the URL (a click, or the panel
   * announcing its own id) and it hasn't caught up yet. Holds the router
   * location key at the time of the request. */
  requestedAt: string | null
}

function openChat(prev: PanelState, chatId: string | null, requestedAt: string | null): PanelState {
  return chatId
    ? { key: chatId, chatId, newCount: prev.newCount, requestedAt }
    : { key: `new-${prev.newCount + 1}`, chatId: null, newCount: prev.newCount + 1, requestedAt }
}

export default function Dashboard() {
  // The active chat lives in the URL (not just component state) so a page
  // reload - or sharing/bookmarking the URL - returns to the SAME chat,
  // not just whatever's most recent. undefined on the bare "/dashboard"
  // path means "new chat" (no id yet - the backend assigns one lazily, on
  // the first message; see ChatPanel's onChatMeta).
  const { chatId } = useParams<{ chatId: string }>()
  const { key: locationKey } = useLocation()
  const navigate = useNavigate()
  const urlChatId = chatId ?? null

  const [sidebarOpen, setSidebarOpen] = useState(
    () => typeof window !== "undefined" && window.innerWidth >= MOBILE_BREAKPOINT,
  )
  const [route, setRoute] = useState<RouteInfo | null>(null)
  // Bumped whenever a chat is created (or presumably updated) so the
  // sidebar's chat list knows to refetch, without prop-drilling the list
  // itself back up here.
  const [chatsVersion, setChatsVersion] = useState(0)
  const [panel, setPanel] = useState<PanelState>(() => ({
    key: urlChatId ?? "new-0",
    chatId: urlChatId,
    newCount: 0,
    requestedAt: null,
  }))

  // Keep the panel in step with the URL. Adjusting state during render (with
  // a guard) is React's pattern for this - no effect, no extra paint.
  if (panel.requestedAt !== null) {
    if (urlChatId === panel.chatId) {
      setPanel({ ...panel, requestedAt: null }) // the router caught up with what we asked for
    } else if (locationKey !== panel.requestedAt) {
      // The router moved, but somewhere we didn't ask for: Back/Forward or a
      // pasted link landed mid-request. Show what the URL says.
      setPanel(openChat(panel, urlChatId, null))
      setRoute(null)
    }
    // else: still waiting for the router to apply our own navigation.
  } else if (urlChatId !== panel.chatId) {
    // Moved by something other than our own handlers (Back/Forward, a link).
    setPanel(openChat(panel, urlChatId, null))
    setRoute(null)
  }

  // Mirrors the header's own h1 exactly, so the tab title is actually
  // useful with several searches open in different tabs.
  useDocumentTitle(route ? `${route.origin} → ${route.destination} - FlyScout` : "Flight search - FlyScout")

  function handleNewChat() {
    setPanel((p) => openChat(p, null, locationKey))
    setRoute(null)
    navigate("/dashboard")
  }

  function handleSelectChat(id: string) {
    if (id === panel.chatId) return
    setPanel((p) => openChat(p, id, locationKey))
    setRoute(null)
    navigate(`/dashboard/${id}`)
  }

  function handleChatMeta(chat: { id: string; title: string }) {
    // The panel just learned its own id (a brand-new chat's first message):
    // follow it in the URL WITHOUT remounting - same key, so the live
    // WebSocket and the reply still streaming over it survive. Remounting
    // here once dropped replies mid-stream (no typing indicator, reply
    // silently lost) - see git history. If the id is the one already shown
    // (a resumed chat echoing itself) there's nothing to change at all.
    setPanel((p) => (p.chatId === chat.id ? p : { ...p, chatId: chat.id, requestedAt: locationKey }))
    // `replace` so the pre-assignment "/dashboard" doesn't linger in back-button history.
    if (chat.id !== urlChatId) navigate(`/dashboard/${chat.id}`, { replace: true })
    setChatsVersion((v) => v + 1)
  }

  return (
    <div className="flex h-svh bg-muted">
      {sidebarOpen && (
        <>
          {/* Backdrop - mobile only. At md+ the sidebar sits in normal flex
              flow (pushing the chat over, per Sidebar.tsx's md:static),
              so there's nothing under it to dim. */}
          <div
            className="fixed inset-0 z-30 bg-black/50 md:hidden"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
          />
          <Sidebar
            activeChatId={panel.chatId}
            chatsVersion={chatsVersion}
            onNewChat={handleNewChat}
            onSelectChat={handleSelectChat}
            onClose={() => setSidebarOpen(false)}
          />
        </>
      )}

      <main className="flex min-w-0 flex-1 flex-col bg-background">
        <VerifyEmailBanner />
        <header className="flex items-center gap-3 border-b border-border px-4 py-3">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
          >
            <PanelLeft className="h-4 w-4" />
          </Button>
          {route ? (
            <h1 className="flex items-baseline gap-2 text-sm font-semibold text-foreground">
              <span className="text-base">
                {route.origin} <span className="text-muted-foreground">→</span> {route.destination}
              </span>
              <span className="text-xs font-normal text-muted-foreground">
                {route.isRoundTrip ? "Round trip" : "One-way"} · {route.count} option{route.count === 1 ? "" : "s"}
              </span>
            </h1>
          ) : (
            <h1 className="text-sm font-semibold text-foreground">Flight search</h1>
          )}
        </header>

        <div className="min-h-0 flex-1">
          <ChatPanel key={panel.key} chatId={panel.chatId} onRouteUpdate={setRoute} onChatMeta={handleChatMeta} />
        </div>
      </main>
    </div>
  )
}
