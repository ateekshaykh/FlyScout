import { render } from "@testing-library/react"
import type { ReactElement } from "react"
import { MemoryRouter } from "react-router-dom"
import { vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { AuthContext, type AuthContextValue } from "@/lib/auth-context"
import { ToastProvider } from "@/lib/toast"

export const ADA = { id: "u-1", name: "Ada Lovelace", email: "ada@example.com" }

/** A signed-in auth context with every action a spy; override what a test cares about. */
export function authValue(overrides: Partial<AuthContextValue> = {}): AuthContextValue {
  return {
    user: ADA,
    token: "jwt-token",
    login: vi.fn(),
    register: vi.fn(),
    updateName: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    ...overrides,
  }
}

/** Renders `ui` inside everything the real app provides: auth, toasts, tooltips and a router. */
export function renderApp(ui: ReactElement, { route = "/", auth = authValue() }: { route?: string; auth?: AuthContextValue } = {}) {
  return render(
    <AuthContext.Provider value={auth}>
      <ToastProvider>
        <TooltipProvider>
          <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
        </TooltipProvider>
      </ToastProvider>
    </AuthContext.Provider>,
  )
}

/** A promise you resolve or reject by hand - for asserting what the UI shows WHILE a request is pending. */
export function deferred<T = void>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}
