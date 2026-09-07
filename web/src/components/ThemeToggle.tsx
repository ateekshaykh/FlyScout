import { useEffect, useState } from "react"
import { Moon, Sun } from "lucide-react"

import { Button } from "@/components/ui/button"
import { applyTheme, getStoredTheme, type Theme } from "@/lib/theme"

/** Compact icon-only toggle for pages outside the dashboard (Landing,
 * Login, Register) - Sidebar.tsx has its own labeled version for inside
 * the dashboard, kept separate since its full-width "Dark theme"/"Light
 * theme" text label doesn't fit a floating corner button here. */
export function ThemeToggle({ className }: { className?: string }) {
  const [theme, setTheme] = useState<Theme>("light")

  useEffect(() => {
    setTheme(getStoredTheme())
  }, [])

  function toggle() {
    const next: Theme = theme === "light" ? "dark" : "light"
    setTheme(next)
    applyTheme(next)
  }

  return (
    <Button
      type="button"
      onClick={toggle}
      variant="outline"
      size="icon"
      className={className}
      aria-label={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
    >
      {theme === "light" ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
    </Button>
  )
}
