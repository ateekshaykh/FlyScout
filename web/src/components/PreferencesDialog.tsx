import { useEffect, useState } from "react"
import type { FormEvent } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { apiErrorMessage, getPreferences, updatePreferences, type UserPreferences } from "@/lib/api"
import { useToast } from "@/lib/toast"

const EMPTY_PREFERENCES: UserPreferences = {
  max_stops: null,
  preferred_cabin: null,
  preferred_airlines: [],
  avoided_airlines: [],
  max_price: null,
  notes: null,
}

// Plain <select>, styled to match Input's own field look - there's no
// shadcn Select primitive in components/ui/ yet, and introducing a second,
// differently-styled control just for two fields isn't worth it here.
const selectClassName =
  "h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none transition-colors focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 md:text-sm dark:bg-input/30"

function parseAirlines(value: string): string[] {
  return value
    .split(",")
    .map((s) => s.trim().toUpperCase())
    .filter(Boolean)
}

export function PreferencesDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const toast = useToast()
  const [prefs, setPrefs] = useState<UserPreferences>(EMPTY_PREFERENCES)
  // The two airline fields are edited as plain comma-separated text and
  // only parsed into an array on submit - splitting/rejoining on every
  // keystroke would fight normal typing (e.g. a trailing comma while
  // still typing the next code).
  const [preferredAirlinesText, setPreferredAirlinesText] = useState("")
  const [avoidedAirlinesText, setAvoidedAirlinesText] = useState("")
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Re-fetch fresh from the server every time the dialog opens - it can
  // have changed since it was last opened (e.g. the agent saved something
  // via chat in the meantime), so a stale local copy would be wrong.
  //
  // Watches the `open` PROP directly rather than wrapping onOpenChange -
  // this dialog is opened by a separate Sidebar button flipping `open`
  // externally (setPreferencesOpen(true)), not by a DialogTrigger inside
  // this component, and the underlying Dialog primitive only calls
  // onOpenChange for transitions IT initiates (Escape, the close button) -
  // never just because its `open` prop changed from outside. An
  // onOpenChange-based version of this fetch silently never ran.
  useEffect(() => {
    if (!open) return
    let cancelled = false
    setError(null)
    setLoading(true)
    getPreferences()
      .then((result) => {
        if (cancelled) return
        setPrefs(result)
        setPreferredAirlinesText(result.preferred_airlines.join(", "))
        setAvoidedAirlinesText(result.avoided_airlines.join(", "))
      })
      .catch(() => {
        if (!cancelled) setError("Couldn't load your preferences - please try again.")
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open])

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      // Always sends every field (a PUT, not a partial update) - unlike
      // the agent's own save_preference tool, this is the one path that
      // can actually clear a preference back to "no preference".
      await updatePreferences({
        ...prefs,
        preferred_airlines: parseAirlines(preferredAirlinesText),
        avoided_airlines: parseAirlines(avoidedAirlinesText),
      })
      onOpenChange(false)
      toast("Preferences saved")
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't save your preferences - please try again."))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>Travel preferences</DialogTitle>
            <DialogDescription>
              Never applied automatically - use the "Apply my preferences" button above the message
              box (or just ask) to use these for a search. FlyScout can also save new ones directly
              from chat - try saying "I only like non-stop flights."
            </DialogDescription>
          </DialogHeader>

          <div className="max-h-[60vh] space-y-4 overflow-y-auto py-4">
            <div className="space-y-2">
              <Label htmlFor="pref-stops" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Stops
              </Label>
              <select
                id="pref-stops"
                className={selectClassName}
                value={prefs.max_stops ?? ""}
                onChange={(e) => setPrefs((p) => ({ ...p, max_stops: e.target.value ? Number(e.target.value) : null }))}
                disabled={loading}
              >
                <option value="">Any number of stops</option>
                <option value="1">Nonstop only</option>
                <option value="2">1 stop or fewer</option>
                <option value="3">2 stops or fewer</option>
              </select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="pref-cabin" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Cabin class
              </Label>
              <select
                id="pref-cabin"
                className={selectClassName}
                value={prefs.preferred_cabin ?? ""}
                onChange={(e) => setPrefs((p) => ({ ...p, preferred_cabin: e.target.value || null }))}
                disabled={loading}
              >
                <option value="">No preference</option>
                <option value="economy">Economy</option>
                <option value="premium_economy">Premium economy</option>
                <option value="business">Business</option>
                <option value="first">First</option>
              </select>
            </div>

            <div className="space-y-2">
              <Label
                htmlFor="pref-preferred-airlines"
                className="text-xs font-semibold tracking-wide text-muted-foreground uppercase"
              >
                Preferred airlines
              </Label>
              <Input
                id="pref-preferred-airlines"
                placeholder="e.g. 6E, UK"
                value={preferredAirlinesText}
                onChange={(e) => setPreferredAirlinesText(e.target.value)}
                disabled={loading}
              />
              <p className="text-[10px] text-muted-foreground">Comma-separated IATA codes or alliance names.</p>
            </div>

            <div className="space-y-2">
              <Label
                htmlFor="pref-avoided-airlines"
                className="text-xs font-semibold tracking-wide text-muted-foreground uppercase"
              >
                Airlines to avoid
              </Label>
              <Input
                id="pref-avoided-airlines"
                placeholder="e.g. SG"
                value={avoidedAirlinesText}
                onChange={(e) => setAvoidedAirlinesText(e.target.value)}
                disabled={loading}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="pref-max-price" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Maximum price
              </Label>
              <Input
                id="pref-max-price"
                type="number"
                min={0}
                placeholder="No limit"
                value={prefs.max_price ?? ""}
                onChange={(e) => setPrefs((p) => ({ ...p, max_price: e.target.value ? Number(e.target.value) : null }))}
                disabled={loading}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="pref-notes" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Other notes
              </Label>
              <Textarea
                id="pref-notes"
                placeholder="e.g. prefers a window seat, vegetarian meal"
                value={prefs.notes ?? ""}
                onChange={(e) => setPrefs((p) => ({ ...p, notes: e.target.value || null }))}
                disabled={loading}
              />
              <p className="text-[10px] text-muted-foreground">
                Reminders only - Google Flights has no way to filter by these, so they're never used
                to narrow a search.
              </p>
            </div>

            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitting || loading}>
              {submitting ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
