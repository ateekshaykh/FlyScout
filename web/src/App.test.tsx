import { render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

import App from "./App"

// The dashboard (chat, sidebar, WebSocket) has its own tests; here it's a stub
// so this file tests the app's ROUTING and session handling.
vi.mock("@/pages/Dashboard", async () => {
  const { useParams } = await import("react-router-dom")
  return {
    default: function DashboardStub() {
      const { chatId } = useParams()
      return <div>dashboard stub {chatId ?? "(new chat)"}</div>
    },
  }
})

const SESSION = { token: "jwt-token", user: { id: "u-1", name: "Ada Lovelace", email: "ada@example.com" } }

function visit(path: string, { signedIn = false } = {}) {
  window.history.pushState({}, "", path)
  if (signedIn) localStorage.setItem("flyscout.auth", JSON.stringify(SESSION))
  return render(<App />)
}

beforeEach(() => {
  localStorage.clear()
  document.documentElement.classList.remove("dark")
})

describe("public pages", () => {
  it("/ is the landing page", () => {
    visit("/")
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("finds and filters flight options according to your needs.")
  })

  it("/login and /register show their forms", () => {
    const login = visit("/login")
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument()
    login.unmount()
    visit("/register")
    expect(screen.getByRole("heading", { name: "Create your account" })).toBeInTheDocument()
  })

  it("anything else is a friendly 404", () => {
    visit("/definitely/not/a/page")
    expect(screen.getByText("This page took a wrong turn.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /back to flyscout/i })).toHaveAttribute("href", "/")
  })
})

describe("the dashboard is members-only", () => {
  it("sends a signed-out visitor to /login", () => {
    visit("/dashboard")
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/login")
  })

  it("sends a signed-out visitor to /login for a specific chat too", () => {
    visit("/dashboard/chat-1")
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument()
  })

  it("shows a signed-in user the dashboard straight away on a hard refresh (session restored from storage)", async () => {
    visit("/dashboard", { signedIn: true })
    expect(await screen.findByText("dashboard stub (new chat)")).toBeInTheDocument()
    expect(window.location.pathname).toBe("/dashboard")
  })

  it("opens a specific chat from its URL", async () => {
    visit("/dashboard/chat-42", { signedIn: true })
    expect(await screen.findByText("dashboard stub chat-42")).toBeInTheDocument()
  })

  it("a corrupt stored session is treated as signed out, not a crash", () => {
    localStorage.setItem("flyscout.auth", "{definitely not json")
    visit("/dashboard")
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument()
  })
})

describe("the theme", () => {
  it("is applied from storage as the app starts", async () => {
    localStorage.setItem("flyscout.theme", "dark")
    visit("/login")
    await waitFor(() => expect(document.documentElement).toHaveClass("dark"))
  })

  it("defaults to light", async () => {
    visit("/login")
    await waitFor(() => expect(localStorage.getItem("flyscout.theme")).toBe("light"))
    expect(document.documentElement).not.toHaveClass("dark")
  })
})
