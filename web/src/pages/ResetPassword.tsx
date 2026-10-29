import { useState } from "react"
import type { FormEvent } from "react"
import { Link, useLocation } from "react-router-dom"
import { ArrowRight, CheckCircle2 } from "lucide-react"

import { AuthLayout } from "@/components/AuthLayout"
import { Button, buttonVariants } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { PasswordInput } from "@/components/ui/password-input"
import { apiErrorMessage, resetPassword } from "@/lib/api"
import { useDocumentTitle } from "@/lib/useDocumentTitle"
import { cn } from "@/lib/utils"

// The emailed link carries its token in the fragment (#token=...), which
// browsers never send to a server - see backend/email_service.py.
export default function ResetPassword() {
  useDocumentTitle("Choose a new password - FlyScout")
  const { hash } = useLocation()
  const token = new URLSearchParams(hash.replace(/^#/, "")).get("token")

  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [done, setDone] = useState(false)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!token) return
    setError(null)
    setSubmitting(true)
    try {
      await resetPassword(token, password)
      setDone(true)
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't reset your password - please try again."))
    } finally {
      setSubmitting(false)
    }
  }

  if (done) {
    return (
      <AuthLayout>
        <div className="flex flex-col items-center gap-3 text-center">
          <CheckCircle2 className="h-10 w-10 text-primary" />
          <h1 className="text-2xl font-bold text-foreground">Password updated</h1>
          <p className="text-sm text-muted-foreground">You've been signed out everywhere. Sign in with your new password.</p>
          <Link to="/login" className={cn(buttonVariants({ className: "mt-4 h-11 w-full rounded-xl text-base font-semibold" }))}>
            Sign in
          </Link>
        </div>
      </AuthLayout>
    )
  }

  if (!token) {
    return (
      <AuthLayout>
        <h1 className="text-2xl font-bold text-foreground">This link is incomplete</h1>
        <p role="alert" className="mt-2 text-sm text-muted-foreground">
          Open the link from your email again, or ask for a new one.
        </p>
        <p className="mt-6 text-center text-sm">
          <Link to="/forgot-password" className="font-semibold text-primary hover:underline">
            Send me a new link
          </Link>
        </p>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout>
      <h1 className="text-2xl font-bold text-foreground">Choose a new password</h1>
      <p className="mt-2 text-sm text-muted-foreground">Pick something at least 8 characters long.</p>

      <form onSubmit={handleSubmit} className="mt-8 space-y-5">
        <div className="space-y-2">
          <Label htmlFor="password" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            New password
          </Label>
          <PasswordInput
            id="password"
            autoComplete="new-password"
            placeholder="At least 8 characters"
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>

        {error && (
          <div role="alert" className="text-sm text-destructive">
            {error}{" "}
            <Link to="/forgot-password" className="font-semibold underline">
              Get a new link
            </Link>
          </div>
        )}

        <Button type="submit" disabled={submitting} className="h-11 w-full rounded-xl text-base font-semibold">
          {submitting ? "Saving…" : "Set new password"}
          {!submitting && <ArrowRight className="h-4 w-4" />}
        </Button>
      </form>
    </AuthLayout>
  )
}
