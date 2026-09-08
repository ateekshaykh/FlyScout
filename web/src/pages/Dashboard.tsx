import { useRef, useState } from "react"
import { useNavigate, useParams } from "react-router-dom"
import { PanelLeft } from "lucide-react"

import { ChatPanel } from "@/components/ChatPanel"
import { Sidebar } from "@/components/Sidebar"
import { Button } from "@/components/ui/button"
import type { RouteInfo } from "@/lib/flights"
import { useDocumentTitle } from "@/lib/useDocumentTitle"

// Matches Tailwind's md breakpoint. Below it, the sidebar is an overlay
// drawer (hidden by default, opened on demand) rather than a permanent
// column - a fixed 240px sidebar left barely 135px for the chat itself on
// a 375px-wide phone, cutting off text mid-word.
const MOBILE_BREAKPOINT = 768

export default function Dashboard() {
  // The active chat lives in the URL (not just component state) so a page
  // reload - or sharing/bookmarking the URL - returns to the SAME chat,
  // not just whatever's most recent. undefined on the bare "/dashboard"
  // path means "new chat" (no id yet - the backend assigns one lazily, on
  // the first message; see ChatPanel's onChatMeta).
  const { chatId } = useParams<{ chatId: string }>()
  const navigate = useNavigate()

  const [sidebarOpen, setSidebarOpen] = useState(
    () => typeof window !== "undefined" && window.innerWidth >= MOBILE_BREAKPOINT,
  )
  // Only used to distinguish separate "New chat" clicks from each other -
  // chatId is undefined for all of them, so it alone can't tell two blank
  // chats apart (see the panelKey computation below).
  const [chatKey, setChatKey] = useState(0)
  const [route, setRoute] = useState<RouteInfo | null>(null)
  // Bumped whenever a chat is created (or presumably updated) so the
  // sidebar's chat list knows to refetch, without prop-drilling the list
  // itself back up here.
  const [chatsVersion, setChatsVersion] = useState(0)
  // The chat id (if any) the CURRENTLY MOUNTED <ChatPanel> itself reported
  // via onChatMeta - set the moment a brand-new chat learns its own id.
  // This is what lets panelKey (below) tell that self-announcement apart
  // from the user picking a DIFFERENT chat in the sidebar: both change
  // `chatId`, but only the latter should remount the panel. Getting this
  // wrong tears down the live WebSocket mid-response - see git history for
  // the bug this fixed (no typing indicator, reply silently dropped, right
  // as a brand-new chat's first message was still streaming in).
  const selfAnnouncedIdRef = useRef<string | null>(null)

  // Mirrors the header's own h1 exactly, so the tab title is actually
  // useful with several searches open in different tabs.
  useDocumentTitle(route ? `${route.origin} → ${route.destination} - FlyScout` : "Flight search - FlyScout")

  function handleNewChat() {
    selfAnnouncedIdRef.current = null
    setChatKey((k) => k + 1)
    setRoute(null)
    navigate("/dashboard")
  }

  function handleSelectChat(id: string) {
    if (id === chatId) return
    selfAnnouncedIdRef.current = null
    setChatKey((k) => k + 1)
    setRoute(null)
    navigate(`/dashboard/${id}`)
  }

  function handleChatMeta(chat: { id: string; title: string }) {
    selfAnnouncedIdRef.current = chat.id
    // Only a brand-new chat needs the URL updated - resuming an existing
    // one already has chatId set to the same value. `replace` so the
    // pre-assignment "/dashboard" doesn't linger in back-button history.
    if (chat.id !== chatId) navigate(`/dashboard/${chat.id}`, { replace: true })
    setChatsVersion((v) => v + 1)
  }

  // Remount <ChatPanel> (closing its WebSocket and opening a fresh one -
  // the backend hands out a brand-new chat session per connection, so this
  // is what actually switching chats means server-side too) whenever chatId
  // names a DIFFERENT chat than the one currently mounted already announced
  // itself as. Falls back to the chatKey counter while there's no chatId at
  // all, purely to tell separate "New chat" clicks apart from each other.
  const panelKey = chatId && chatId !== selfAnnouncedIdRef.current ? chatId : `new-${chatKey}`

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
            activeChatId={chatId ?? null}
            chatsVersion={chatsVersion}
            onNewChat={handleNewChat}
            onSelectChat={handleSelectChat}
            onClose={() => setSidebarOpen(false)}
          />
        </>
      )}

      <main className="flex min-w-0 flex-1 flex-col bg-background">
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
          <ChatPanel key={panelKey} chatId={chatId ?? null} onRouteUpdate={setRoute} onChatMeta={handleChatMeta} />
        </div>
      </main>
    </div>
  )
}
