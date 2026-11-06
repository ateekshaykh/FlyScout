import { render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import { AuthContext, type AuthContextValue } from "@/lib/auth-context"

import { ProtectedRoute } from "./ProtectedRoute"

function value(user: AuthContextValue["user"]): AuthContextValue {
  return { user, token: user ? "t" : null, login: vi.fn(), register: vi.fn(), updateName: vi.fn(), logout: vi.fn(), logoutAll: vi.fn(), refreshUser: vi.fn(), deleteAccount: vi.fn(), changePassword: vi.fn() }
}

function renderAt(user: AuthContextValue["user"]) {
  return render(
    <AuthContext.Provider value={value(user)}>
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route path="/login" element={<div>login page</div>} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <div>secret dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

describe("ProtectedRoute", () => {
  it("renders its children for a signed-in user", () => {
    renderAt({ id: "u", name: "Ada", email: "a@example.com" })
    expect(screen.getByText("secret dashboard")).toBeInTheDocument()
  })

  it("sends a signed-out visitor to /login without rendering the page", () => {
    renderAt(null)
    expect(screen.getByText("login page")).toBeInTheDocument()
    expect(screen.queryByText("secret dashboard")).not.toBeInTheDocument()
  })
})
