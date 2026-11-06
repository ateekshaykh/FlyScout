import { createContext, useContext } from "react"

import type { AuthUser } from "./api"

export interface StoredAuth {
  token: string
  user: AuthUser
}

export interface AuthContextValue {
  user: AuthUser | null
  token: string | null
  login: (email: string, password: string) => Promise<void>
  register: (name: string, email: string, password: string) => Promise<void>
  updateName: (name: string) => Promise<void>
  /** Re-reads the user from the server (e.g. after verifying their email). */
  refreshUser: () => Promise<void>
  logout: () => void
  /** Changes the password (re-confirming the current one); other devices are signed out, this one stays in. */
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>
  /** Permanently deletes the account (re-confirming the password), then signs out. */
  deleteAccount: (password: string) => Promise<void>
  /** Revokes every session on every device (this one included), then signs out. */
  logoutAll: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error("useAuth() must be used within <AuthProvider>")
  return ctx
}
