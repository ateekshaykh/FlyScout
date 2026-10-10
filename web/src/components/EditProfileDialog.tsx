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
import { apiErrorMessage } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useToast } from "@/lib/toast"

export function EditProfileDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { user, updateName, logoutAll } = useAuth()
  const toast = useToast()
  const [name, setName] = useState(user?.name ?? "")
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  // Re-seed the input from the current name each time the dialog opens,
  // so a previous edit/cancel doesn't leave stale text behind.
  //
  // Watches the `open` PROP directly rather than wrapping onOpenChange -
  // this dialog is opened by a separate Sidebar button flipping `open`
  // externally (setEditProfileOpen(true)), not by a DialogTrigger inside
  // this component, and the underlying Dialog primitive only calls
  // onOpenChange for transitions IT initiates (Escape, the close button) -
  // never just because its `open` prop changed from outside. An
  // onOpenChange-based version of this re-seed silently never ran (same
  // bug found and fixed the same way in the sibling PreferencesDialog.tsx).
  useEffect(() => {
    if (!open) return
    setName(user?.name ?? "")
    setError(null)
  }, [open, user])

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    setError(null)
    setSubmitting(true)
    try {
      await updateName(trimmed)
      onOpenChange(false)
      toast("Profile updated")
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't update your name - please try again."))
    } finally {
      setSubmitting(false)
    }
  }

  async function handleSignOutEverywhere() {
    setError(null)
    try {
      await logoutAll()
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't sign out of all devices - please try again."))
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>Edit profile</DialogTitle>
            <DialogDescription>Update the name shown in FlyScout.</DialogDescription>
          </DialogHeader>

          <div className="space-y-2 py-4">
            <Label htmlFor="profile-name" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              Name
            </Label>
            <Input
              id="profile-name"
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
          </div>

          <div className="border-t pt-4 pb-4">
            <p className="mb-2 text-sm text-muted-foreground">
              Signed in somewhere you no longer trust? This ends every session, on every device, including this one.
            </p>
            <Button type="button" variant="outline" size="sm" onClick={handleSignOutEverywhere}>
              Sign out of all devices
            </Button>
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitting || !name.trim()}>
              {submitting ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
