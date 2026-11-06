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
import { apiErrorMessage, requestEmailChange } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { useToast } from "@/lib/toast-context"

// The address only changes once its owner opens the link we send THERE, so
// all this form can do is ask - and then say where to look.
function ChangeEmailSection() {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const [newEmail, setNewEmail] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [sentTo, setSentTo] = useState<string | null>(null)

  function close() {
    setOpen(false)
    setNewEmail("")
    setPassword("")
    setError(null)
    setSentTo(null)
  }

  async function handleSend() {
    if (!newEmail.trim() || !password) return
    setError(null)
    setSending(true)
    try {
      await requestEmailChange(newEmail.trim(), password)
      setSentTo(newEmail.trim())
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't start the change - please try again."))
    } finally {
      setSending(false)
    }
  }

  if (!open) {
    return (
      <div className="border-t pt-4 pb-4">
        <p className="mb-2 text-sm text-muted-foreground">
          Your email is <strong className="font-medium text-foreground">{user?.email}</strong>. Use a different address to
          sign in and get messages from us.
        </p>
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
          Change email
        </Button>
      </div>
    )
  }

  if (sentTo) {
    return (
      <div role="status" className="space-y-2 border-t pt-4 pb-4">
        <p className="text-sm text-muted-foreground">
          If that address is free, we've sent a link to <strong className="font-medium text-foreground">{sentTo}</strong>.
          Your email changes once you open it; until then you keep signing in with the current one.
        </p>
        <Button type="button" variant="outline" size="sm" onClick={close}>
          Done
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-2 border-t pt-4 pb-4">
      <Label htmlFor="new-email" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        New email
      </Label>
      <Input id="new-email" type="email" autoFocus autoComplete="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
      <Label htmlFor="email-password" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        Your password
      </Label>
      <PasswordInput
        id="email-password"
        autoComplete="current-password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        // Enter must not submit the Edit profile form this sits inside.
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault()
            void handleSend()
          }
        }}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="button" size="sm" disabled={sending || !newEmail.trim() || !password} onClick={handleSend}>
          {sending ? "Sending…" : "Send confirmation link"}
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={sending} onClick={close}>
          Never mind
        </Button>
      </div>
    </div>
  )
}

// Other sessions end when this succeeds (the server moves the token version on),
// but this device is handed a fresh token, so the user stays signed in here.
function ChangePasswordSection() {
  const { changePassword } = useAuth()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState("")
  const [next, setNext] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  function close() {
    setOpen(false)
    setCurrent("")
    setNext("")
    setError(null)
  }

  async function handleSave() {
    if (!current || next.length < 8) return
    setError(null)
    setSaving(true)
    try {
      await changePassword(current, next)
      close()
      toast("Password changed - your other devices were signed out")
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't change your password - please try again."))
    } finally {
      setSaving(false)
    }
  }

  if (!open) {
    return (
      <div className="border-t pt-4 pb-4">
        <p className="mb-2 text-sm text-muted-foreground">Change the password you sign in with.</p>
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
          Change password
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-2 border-t pt-4 pb-4">
      <Label htmlFor="current-password" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        Current password
      </Label>
      <PasswordInput
        id="current-password"
        autoFocus
        autoComplete="current-password"
        value={current}
        onChange={(e) => setCurrent(e.target.value)}
      />
      <Label htmlFor="new-password" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        New password
      </Label>
      <PasswordInput
        id="new-password"
        autoComplete="new-password"
        placeholder="At least 8 characters"
        value={next}
        onChange={(e) => setNext(e.target.value)}
        // Enter must not submit the Edit profile form this sits inside.
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault()
            void handleSave()
          }
        }}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="button" size="sm" disabled={saving || !current || next.length < 8} onClick={handleSave}>
          {saving ? "Saving…" : "Update password"}
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={saving} onClick={close}>
          Never mind
        </Button>
      </div>
    </div>
  )
}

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

      <ChangeEmailSection />
      <ChangePasswordSection />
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
