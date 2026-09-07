import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { LogOut, Moon, Plane, Plus, Sun } from "lucide-react"

import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { EditProfileDialog } from "@/components/EditProfileDialog"
import { useAuth } from "@/lib/auth"
import { applyTheme, getStoredTheme, type Theme } from "@/lib/theme"

function initials(name: string): string {
  const parts = name.trim().split(/\s+/)
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("")
}

export function Sidebar({ onNewChat }: { onNewChat: () => void }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [theme, setTheme] = useState<Theme>("light")
  const [editProfileOpen, setEditProfileOpen] = useState(false)

  useEffect(() => {
    const stored = getStoredTheme()
    setTheme(stored)
    applyTheme(stored)
  }, [])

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
    <aside className="flex h-full w-60 shrink-0 flex-col border-r border-border bg-background">
      <div className="flex items-center gap-2 px-4 py-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary">
          <Plane className="h-4 w-4 -rotate-45 text-primary-foreground" />
        </div>
        <span className="text-lg font-bold text-foreground">FlyScout</span>
      </div>

      <div className="flex-1 px-3">
        <Button onClick={onNewChat} variant="outline" className="w-full justify-start gap-2 rounded-xl">
          <Plus className="h-4 w-4" />
          New chat
        </Button>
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

        <Separator className="my-2" />

        {user && (
          <>
            <button
              type="button"
              onClick={() => setEditProfileOpen(true)}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-muted"
              title="Edit profile"
            >
              <Avatar className="h-8 w-8">
                <AvatarFallback className="bg-primary text-xs text-primary-foreground">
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
