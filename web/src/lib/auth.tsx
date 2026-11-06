import { useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { api, changePasswordRequest, deleteAccountWithPassword, getMe, loginUser, logoutAllDevices, logoutThisDevice, registerUser, updateProfileName } from "./api"
import { AuthContext, type AuthContextValue, type StoredAuth } from "./auth-context"

const STORAGE_KEY = "flyscout.auth"

function readStoredAuth(): StoredAuth | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as StoredAuth) : null
  } catch {
    // Corrupt or inaccessible storage (private browsing, etc.) - just start signed out.
    return null
  }
}

// Applies the token to every axios request via the default header (simplest
// place to set it once). Idempotent, so safe to call from a state initializer.
function setAuthHeader(token: string | null) {
  if (token) api.defaults.headers.common.Authorization = `Bearer ${token}`
  else delete api.defaults.headers.common.Authorization
}

function restoreSession(): StoredAuth | null {
  const stored = readStoredAuth()
  setAuthHeader(stored?.token ?? null)
  return stored
}

export function AuthProvider({ children }: { children: ReactNode }) {
  // Read synchronously (localStorage is sync), so a real logged-in user is
  // never rendered as signed-out for a frame - no separate "ready" state.
  const [auth, setAuth] = useState<StoredAuth | null>(restoreSession)

  // A 401 on a request that carried our token means it was revoked, the
  // account is gone, or it expired - drop the dead session instead of
  // leaving the app half-broken. Login/register 401s (wrong password) never
  // carry a token, so they're untouched.
  useEffect(() => {
    const id = api.interceptors.response.use(undefined, (error) => {
      if (error?.response?.status === 401 && error.config?.headers?.Authorization) {
        persist(null)
      }
      return Promise.reject(error)
    })
    return () => api.interceptors.response.eject(id)
  }, [])

  function persist(next: StoredAuth | null) {
    setAuth(next)
    setAuthHeader(next?.token ?? null)
    try {
      if (next) localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      else localStorage.removeItem(STORAGE_KEY)
    } catch {
      // Storage unavailable - the session just won't survive a reload.
    }
  }

  const value = useMemo<AuthContextValue>(
    () => ({
      user: auth?.user ?? null,
      token: auth?.token ?? null,
      async login(email, password) {
        const res = await loginUser(email, password)
        persist({ token: res.access_token, user: res.user })
      },
      async register(name, email, password) {
        const res = await registerUser(name, email, password)
        persist({ token: res.access_token, user: res.user })
      },
      async updateName(name) {
        const res = await updateProfileName(name)
        persist({ token: res.access_token, user: res.user })
      },
      async refreshUser() {
        if (!auth) return
        // Keep the token we have: it's still the valid one, only the profile changed.
        persist({ token: auth.token, user: await getMe() })
      },
      logout() {
        // Revoke the token server-side, but never make signing out depend on
        // it: if the request fails (offline, server down) the user is still
        // signed out locally right now.
        if (auth?.token) void logoutThisDevice(auth.token).catch(() => {})
        persist(null)
      },
      async changePassword(currentPassword, newPassword) {
        const res = await changePasswordRequest(currentPassword, newPassword)
        persist({ token: res.access_token, user: res.user })
      },
      async deleteAccount(password) {
        await deleteAccountWithPassword(password)
        persist(null)
      },
      async logoutAll() {
        await logoutAllDevices()
        persist(null)
      },
    }),
    [auth],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
