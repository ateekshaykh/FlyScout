import { createContext, useContext, useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { api, loginUser, registerUser, updateProfileName, type AuthUser } from "./api"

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
