import { useState } from "react"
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
import { PasswordInput } from "@/components/ui/password-input"
import { apiErrorMessage } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { useToast } from "@/lib/toast-context"

// Permanent, so it's two steps (reveal, then confirm with the password) and the
// password is asked for again even though the user is signed in.
function DeleteAccountSection() {
  const { deleteAccount } = useAuth()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)

  async function handleDelete() {
    if (!password) return
    setError(null)
    setDeleting(true)
    try {
      await deleteAccount(password)
      // Signed out now, so the protected page is already redirecting to sign-in.
      toast("Your account has been deleted")
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't delete your account - please try again."))
      setDeleting(false)
    }
  }

  function cancel() {
    setConfirming(false)
    setPassword("")
    setError(null)
  }

  if (!confirming) {
    return (
      <div className="border-t pt-4 pb-4">
        <p className="mb-2 text-sm text-muted-foreground">
          Permanently delete your account along with your chats and saved preferences. This can't be undone.
        </p>
        <Button type="button" variant="destructive" size="sm" onClick={() => setConfirming(true)}>
          Delete account
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-2 border-t pt-4 pb-4">
      <Label htmlFor="delete-password" className="text-xs font-semibold tracking-wide text-destructive uppercase">
        Confirm with your password
      </Label>
      <PasswordInput
        id="delete-password"
        autoFocus
        autoComplete="current-password"
        placeholder="Your password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        // Enter must not submit the Edit profile form this sits inside.
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault()
            void handleDelete()
          }
        }}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="button" variant="destructive" size="sm" disabled={deleting || !password} onClick={handleDelete}>
          {deleting ? "Deleting…" : "Permanently delete my account"}
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={deleting} onClick={cancel}>
          Keep my account
        </Button>
      </div>
    </div>
  )
}

// Rendered only while the dialog is open (Radix unmounts DialogContent when
// closed), so every open starts from the current name with no stale error.
// Deliberately not an effect watching `open` - this dialog is opened by a
// separate Sidebar button flipping the prop from outside, which a
// DialogTrigger/onOpenChange-based reset would never see.
function EditProfileForm({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  const { user, updateName, logoutAll } = useAuth()
  const toast = useToast()
  const [name, setName] = useState(user?.name ?? "")
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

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

      <DeleteAccountSection />

      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        <Button type="submit" disabled={submitting || !name.trim()}>
          {submitting ? "Saving…" : "Save"}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function EditProfileDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <EditProfileForm onOpenChange={onOpenChange} />
      </DialogContent>
    </Dialog>
  )
}
