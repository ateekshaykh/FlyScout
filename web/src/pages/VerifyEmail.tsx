import { useEffect, useRef, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import { CheckCircle2, Loader2, XCircle } from "lucide-react"

import { AuthLayout } from "@/components/AuthLayout"
import { buttonVariants } from "@/components/ui/button"
import { apiErrorMessage, confirmEmailChange, verifyEmail } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { useDocumentTitle } from "@/lib/useDocumentTitle"
import { cn } from "@/lib/utils"

type Status = { state: "verifying" } | { state: "done" } | { state: "failed"; message: string }

// The emailed link carries its token in the fragment (#token=...), which
// browsers never send to a server - see backend/email_service.py.
const COPY = {
  verify: { redeem: verifyEmail, title: "Confirm your email", done: "Email confirmed", doneText: "Thanks - your email address is verified.", fail: "Couldn't confirm your email" },
  change: {
    redeem: confirmEmailChange,
    title: "Confirm your new email",
    done: "Email address updated",
    doneText: "Your account now uses this address - sign in with it from now on.",
    fail: "Couldn't update your email",
  },
}

/** `kind` picks which emailed link this page redeems: the address-verification one, or an email change. */
export default function VerifyEmail({ kind = "verify" }: { kind?: keyof typeof COPY }) {
  const copy = COPY[kind]
  useDocumentTitle(`${copy.title} - FlyScout`)
  const { hash } = useLocation()
  const { user, refreshUser } = useAuth()
  const token = new URLSearchParams(hash.replace(/^#/, "")).get("token")
  const [status, setStatus] = useState<Status>(
    token ? { state: "verifying" } : { state: "failed", message: "This link is incomplete - open it again from the email." },
  )
  // A token works once, so the dev-mode double effect must not spend it twice.
  const started = useRef(false)

  useEffect(() => {
    if (!token || started.current) return
    started.current = true
    copy
      .redeem(token)
      .then(async () => {
        // If this browser is signed in as that user, update the banner too.
        if (user) {
          try {
            await refreshUser()
          } catch {
            // The banner will catch up on its own next time; the email IS verified.
          }
        }
        setStatus({ state: "done" })
      })
      .catch((err) => setStatus({ state: "failed", message: apiErrorMessage(err, "Couldn't confirm your email - please try again.") }))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once for the token in the link
  }, [])

  const home = user ? "/dashboard" : "/login"

  return (
    <AuthLayout>
      {status.state === "verifying" && (
        <div role="status" className="flex flex-col items-center gap-3 py-4 text-center">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
          <p className="text-sm text-muted-foreground">Confirming your email…</p>
        </div>
      )}

      {status.state === "done" && (
        <div className="flex flex-col items-center gap-3 text-center">
          <CheckCircle2 className="h-10 w-10 text-primary" />
          <h1 className="text-2xl font-bold text-foreground">{copy.done}</h1>
          <p className="text-sm text-muted-foreground">{copy.doneText}</p>
          <Link to={home} className={cn(buttonVariants({ className: "mt-4 h-11 w-full rounded-xl text-base font-semibold" }))}>
            {user ? "Continue to FlyScout" : "Sign in"}
          </Link>
        </div>
      )}

      {status.state === "failed" && (
        <div className="flex flex-col items-center gap-3 text-center">
          <XCircle className="h-10 w-10 text-destructive" />
          <h1 className="text-2xl font-bold text-foreground">{copy.fail}</h1>
          <p role="alert" className="text-sm text-muted-foreground">
            {status.message}
          </p>
          <p className="text-sm text-muted-foreground">{kind === "verify" ? 'Sign in and use "Resend email" to get a fresh link.' : "Sign in and start the change again to get a fresh link."}</p>
          <Link
            to={home}
            className={cn(buttonVariants({ variant: "outline", className: "mt-4 h-11 w-full rounded-xl text-base font-semibold" }))}
          >
            {user ? "Back to FlyScout" : "Sign in"}
          </Link>
        </div>
      )}
    </AuthLayout>
  )
}
