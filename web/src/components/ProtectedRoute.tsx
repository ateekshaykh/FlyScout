import type { ReactNode } from "react"
import { Navigate } from "react-router-dom"

import { useAuth } from "@/lib/auth"

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { user, isReady } = useAuth()

  // Wait for the localStorage-restore effect in AuthProvider to run once,
  // so a real logged-in user isn't bounced to /login on a hard refresh.
  if (!isReady) return null

  if (!user) return <Navigate to="/login" replace />

  return <>{children}</>
}
