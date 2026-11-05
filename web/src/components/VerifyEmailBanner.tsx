import { useEffect, useState } from "react"
import { MailWarning } from "lucide-react"

import { Button } from "@/components/ui/button"
import { apiErrorMessage, resendVerificationEmail } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { useToast } from "@/lib/toast-context"

// Shown to anyone who hasn't confirmed their email. Nothing is blocked while
// it's up - it just keeps the link one click away.
export function VerifyEmailBanner() {
  const { user, refreshUser } = useAuth()
  const toast = useToast()
  const [sending, setSending] = useState(false)
  const unverified = !!user && !user.email_verified

  // The stored profile can be stale (the link may have been opened in another
  // browser), so check once with the server before nagging.
  useEffect(() => {
    if (!unverified) return
    void (async () => {
      try {
        await refreshUser()
      } catch {
        // Offline or signed out meanwhile: keep showing what we have.
      }
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once on mount; refreshUser changes identity with every auth update
  }, [])

  if (!user || !unverified) return null

  async function handleResend() {
    setSending(true)
    try {
      await resendVerificationEmail()
      toast("Verification email sent")
    } catch (err) {
      toast(apiErrorMessage(err, "Couldn't send the email - please try again."))
    } finally {
      setSending(false)
    }
  }

  return (
    <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-2 glass-bar border-b border-border px-4 py-2 text-sm">
      <MailWarning className="h-4 w-4 shrink-0 text-muted-foreground" />
      <span className="min-w-0 flex-1 text-foreground">
        Please confirm your email address - we sent a link to <strong className="font-medium">{user.email}</strong>.
      </span>
      <Button type="button" variant="outline" size="sm" onClick={handleResend} disabled={sending}>
        {sending ? "Sending…" : "Resend email"}
      </Button>
    </div>
  )
}
