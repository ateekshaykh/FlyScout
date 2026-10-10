import { useEffect, useState } from "react"
import type { MouseEvent } from "react"
import { useNavigate } from "react-router-dom"
import { LogOut, MessageSquare, Moon, Plane, Plus, SlidersHorizontal, Sun, Trash2 } from "lucide-react"

import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { EditProfileDialog } from "@/components/EditProfileDialog"
import { PreferencesDialog } from "@/components/PreferencesDialog"
import { useAuth } from "@/lib/auth-context"
import { deleteChat, listChats, type ChatSummary } from "@/lib/api"
import { applyTheme, getStoredTheme, type Theme } from "@/lib/theme"

function initials(name: string): string {
  const parts = name.trim().split(/\s+/)
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("")
}

interface SidebarProps {
  onNewChat: () => void
  onClose?: () => void
  /** The chat currently open in the main panel, or null for a new/blank one - highlighted in the list. */
  activeChatId: string | null
  onSelectChat: (chatId: string) => void
  /** Bumped by Dashboard whenever a chat is created, so the list refetches
   * without this component needing to know why. */
  chatsVersion: number
}

export function Sidebar({ onNewChat, onClose, activeChatId, onSelectChat, chatsVersion }: SidebarProps) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [theme, setTheme] = useState<Theme>(getStoredTheme)
  const [editProfileOpen, setEditProfileOpen] = useState(false)
  const [preferencesOpen, setPreferencesOpen] = useState(false)
  const [chats, setChats] = useState<ChatSummary[]>([])

  // Make the document match the stored theme on mount (the toggle below
  // keeps them in sync from then on).
  useEffect(() => {
    applyTheme(theme)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount only; toggling applies the theme itself
  }, [])

  // Refetches whenever a chat is created (chatsVersion) - a brand-new chat
  // won't otherwise appear in this list until then, since it's created
  // lazily by the backend on the first message, not up front.
  useEffect(() => {
    let cancelled = false
    listChats()
      .then((result) => {
        if (!cancelled) setChats(result)
      })
      .catch(() => {
        // Sidebar history is a convenience, not core functionality - fail
        // quietly rather than showing an error where "New chat" still works.
      })
    return () => {
      cancelled = true
    }
  }, [chatsVersion])

  // Escape closes the mobile drawer (see Dashboard.tsx) - a no-op at md+
  // widths, where onClose is never passed since the sidebar isn't an
  // overlay there.
  useEffect(() => {
    if (!onClose) return
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose?.()
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [onClose])

  // Stays self-contained (fetch + delete both live here, same as the list
  // fetch above) rather than lifting chats state up to Dashboard just for
  // this. Falls back to "New chat" when the deleted chat was the one
  // currently open, via the same handler the button already uses - there's
  // nothing left to show otherwise.
  async function handleDeleteChat(e: MouseEvent, id: string) {
    e.stopPropagation() // don't also trigger onSelectChat on the row underneath
    const wasActive = id === activeChatId
    setChats((prev) => prev.filter((c) => c.id !== id)) // optimistic
    try {
      await deleteChat(id)
    } catch {
      // Reconcile with the server rather than leaving a chat permanently
      // hidden that failed to actually delete.
      listChats()
        .then(setChats)
        .catch(() => {})
      return
    }
    if (wasActive) onNewChat()
  }

  function toggleTheme() {
    const next: Theme = theme === "light" ? "dark" : "light"
    setTheme(next)
    applyTheme(next)
  }

  function handleSignOut() {
    logout()
    navigate("/login", { replace: true })
  }

  return (
    <aside className="fixed inset-y-0 left-0 z-40 flex h-full w-60 shrink-0 flex-col border-r border-border bg-background md:static md:z-auto">
      <div className="flex items-center gap-2 px-4 py-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)]">
          <Plane className="h-4 w-4 -rotate-45 text-white" />
        </div>
        <span className="text-lg font-bold text-foreground">FlyScout</span>
      </div>

      <div className="flex min-h-0 flex-1 flex-col px-3">
        <Button onClick={onNewChat} variant="outline" className="w-full shrink-0 justify-start gap-2 rounded-xl">
          <Plus className="h-4 w-4" />
          New chat
        </Button>

        <nav className="mt-3 min-h-0 flex-1 space-y-0.5 overflow-y-auto" aria-label="Past chats">
          {chats.length === 0 ? (
            <p className="px-2 py-3 text-xs text-muted-foreground">No past searches yet.</p>
          ) : (
            chats.map((chat) => (
              <div
                key={chat.id}
                className={`group flex items-center rounded-lg ${chat.id === activeChatId ? "bg-muted" : "hover:bg-muted"}`}
              >
                <button
                  type="button"
                  onClick={() => onSelectChat(chat.id)}
                  title={chat.title}
                  className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg py-2 pl-2 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 ${
                    chat.id === activeChatId ? "font-medium text-foreground" : "text-muted-foreground group-hover:text-foreground"
                  }`}
                >
                  <MessageSquare className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{chat.title}</span>
                </button>
                {/* Hover/focus-revealed rather than always-on - a trash can
                    next to every row, all the time, invites misclicks on a
                    destructive action nobody asked to see yet. */}
                <button
                  type="button"
                  onClick={(e) => handleDeleteChat(e, chat.id)}
                  title="Delete chat"
                  aria-label={`Delete "${chat.title}"`}
                  className="mr-1 shrink-0 rounded-md p-1.5 text-muted-foreground opacity-0 outline-none transition hover:bg-destructive/10 hover:text-destructive focus-visible:opacity-100 focus-visible:ring-3 focus-visible:ring-ring/50 group-hover:opacity-100 group-active:opacity-100"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))
          )}
        </nav>
      </div>

      <div className="space-y-1 px-3 pb-3">
        <Button onClick={toggleTheme} variant="ghost" className="w-full justify-start gap-2 text-muted-foreground">
          {/* Label names the mode you'll SWITCH TO, matching the icon - not the current mode. */}
          {theme === "light" ? (
            <>
              <Moon className="h-4 w-4" />
              Dark theme
            </>
          ) : (
            <>
              <Sun className="h-4 w-4" />
              Light theme
            </>
          )}
        </Button>

        <Button onClick={() => setPreferencesOpen(true)} variant="ghost" className="w-full justify-start gap-2 text-muted-foreground">
          <SlidersHorizontal className="h-4 w-4" />
          Preferences
        </Button>
        <PreferencesDialog open={preferencesOpen} onOpenChange={setPreferencesOpen} />

        <Separator className="my-2" />

        {user && (
          <>
            <button
              type="button"
              onClick={() => setEditProfileOpen(true)}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
              title="Edit profile"
            >
              <Avatar className="h-8 w-8">
                <AvatarFallback className="bg-gradient-to-br from-[var(--brand-from)] to-[var(--brand-to)] text-xs text-white">
                  {initials(user.name)}
                </AvatarFallback>
              </Avatar>
              <div className="min-w-0">
                <div className="truncate text-sm font-medium text-foreground">{user.name}</div>
                <div className="truncate text-xs text-muted-foreground">{user.email}</div>
              </div>
            </button>
            <EditProfileDialog open={editProfileOpen} onOpenChange={setEditProfileOpen} />
          </>
        )}

        <Button
          onClick={handleSignOut}
          variant="ghost"
          className="w-full justify-start gap-2 text-muted-foreground hover:text-destructive"
        >
          <LogOut className="h-4 w-4" />
          Sign out
        </Button>
      </div>
    </aside>
  )
}
