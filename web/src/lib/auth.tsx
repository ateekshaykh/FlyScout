import { createContext, useContext, useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { api, loginUser, logoutAllDevices, registerUser, updateProfileName, type AuthUser } from "./api"

const STORAGE_KEY = "flyscout.auth"

interface StoredAuth {
  token: string
  user: AuthUser
}

interface AuthContextValue {
  user: AuthUser | null
  token: string | null
  isReady: boolean
  login: (email: string, password: string) => Promise<void>
  register: (name: string, email: string, password: string) => Promise<void>
  updateName: (name: string) => Promise<void>
  logout: () => void
  /** Revokes every session on every device (this one included), then signs out. */
  logoutAll: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

function readStoredAuth(): StoredAuth | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as StoredAuth) : null
  } catch {
    // Corrupt or inaccessible storage (private browsing, etc.) - just start signed out.
    return null
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<StoredAuth | null>(null)
  const [isReady, setIsReady] = useState(false)

  // Restore session on first load, and apply the token to every future
  // axios request via the default header (simplest place to set it once).
  useEffect(() => {
    const stored = readStoredAuth()
    if (stored) {
      api.defaults.headers.common.Authorization = `Bearer ${stored.token}`
      setAuth(stored)
    }
    setIsReady(true)
  }, [])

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
    if (next) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      api.defaults.headers.common.Authorization = `Bearer ${next.token}`
    } else {
      localStorage.removeItem(STORAGE_KEY)
      delete api.defaults.headers.common.Authorization
    }
  }

  const value = useMemo<AuthContextValue>(
    () => ({
      user: auth?.user ?? null,
      token: auth?.token ?? null,
      isReady,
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
      logout() {
        persist(null)
      },
      async logoutAll() {
        await logoutAllDevices()
        persist(null)
      },
    }),
    [auth, isReady],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error("useAuth() must be used within <AuthProvider>")
  return ctx
}
