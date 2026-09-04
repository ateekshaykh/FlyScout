import { useState } from "react"
import { PanelLeft } from "lucide-react"

import { ChatPanel } from "@/components/ChatPanel"
import { Sidebar } from "@/components/Sidebar"
import { Button } from "@/components/ui/button"
import type { RouteInfo } from "@/lib/flights"

export default function Dashboard() {
  const [sidebarOpen, setSidebarOpen] = useState(true)
  // Bumping this remounts <ChatPanel>, which closes the old WebSocket and
  // opens a fresh one - the backend hands out a brand-new chat session per
  // connection, so this is what "New chat" actually means server-side too.
  const [chatKey, setChatKey] = useState(0)
  const [route, setRoute] = useState<RouteInfo | null>(null)

  function handleNewChat() {
    setChatKey((k) => k + 1)
    setRoute(null)
  }

  return (
    <div className="flex h-svh bg-slate-50 dark:bg-slate-900">
      {sidebarOpen && <Sidebar onNewChat={handleNewChat} />}

      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
          >
            <PanelLeft className="h-4 w-4" />
          </Button>
          {route ? (
            <h1 className="flex items-baseline gap-2 text-sm font-semibold text-slate-900 dark:text-white">
              <span className="text-base">
                {route.origin} <span className="text-slate-400 dark:text-slate-500">→</span> {route.destination}
              </span>
              <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
                {route.isRoundTrip ? "Round trip" : "One-way"} · {route.count} option{route.count === 1 ? "" : "s"}
              </span>
            </h1>
          ) : (
            <h1 className="text-sm font-semibold text-slate-900 dark:text-white">Flight search</h1>
          )}
        </header>

        <div className="min-h-0 flex-1">
          <ChatPanel key={chatKey} onRouteUpdate={setRoute} />
        </div>
      </main>
    </div>
  )
}
