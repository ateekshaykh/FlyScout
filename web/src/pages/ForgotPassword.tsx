import { useState } from "react"
import type { FormEvent } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, Mail } from "lucide-react"

import { AuthLayout } from "@/components/AuthLayout"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { apiErrorMessage, requestPasswordReset } from "@/lib/api"
import { useDocumentTitle } from "@/lib/useDocumentTitle"

export default function ForgotPassword() {
  useDocumentTitle("Reset your password - FlyScout")

  const [email, setEmail] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  // The address we asked about, once the request went through.
  const [sentTo, setSentTo] = useState<string | null>(null)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await requestPasswordReset(email)
      setSentTo(email.trim())
    } catch (err) {
      setError(apiErrorMessage(err, "Couldn't send the email - please try again."))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout>
      {sentTo ? (
        <div role="status">
          <h1 className="text-2xl font-bold text-foreground">Check your email</h1>
          {/* Deliberately the same wording whether or not the address has an
              account - the server doesn't say, so neither can this page. */}
          <p className="mt-2 text-sm text-muted-foreground">
            If there's a FlyScout account for <strong className="font-medium text-foreground">{sentTo}</strong>, we've
            sent a link to choose a new password. It works once and expires in an hour.
          </p>
          <p className="mt-6 text-center text-sm text-muted-foreground">
            <Link to="/login" className="font-semibold text-primary hover:underline">
              Back to sign in
            </Link>
          </p>
        </div>
      ) : (
        <>
          <h1 className="text-2xl font-bold text-foreground">Forgot your password?</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Enter your email and we'll send you a link to choose a new one.
          </p>

          <form onSubmit={handleSubmit} className="mt-8 space-y-5">
            <div className="space-y-2">
              <Label htmlFor="email" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Email
              </Label>
              <div className="relative">
                <Mail className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  className="pl-9"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
            </div>

            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}

            <Button type="submit" disabled={submitting} className="h-11 w-full rounded-xl text-base font-semibold">
              {submitting ? "Sending…" : "Send reset link"}
              {!submitting && <ArrowRight className="h-4 w-4" />}
            </Button>
          </form>

          <p className="mt-6 text-center text-sm text-muted-foreground">
            Remembered it?{" "}
            <Link to="/login" className="font-semibold text-primary hover:underline">
              Sign in
            </Link>
          </p>
        </>
      )}
    </AuthLayout>
  )
}
