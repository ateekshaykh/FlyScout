import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { Route, Routes, useNavigationType } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import { authValue, deferred, renderApp } from "@/test/utils"

import Login from "./Login"
import Register from "./Register"

function serverError(detail: unknown, status = 401) {
  return new AxiosError("failed", String(status), undefined, null, {
    data: { detail },
    status,
    statusText: "",
    headers: {},
    config: {} as InternalAxiosRequestConfig,
  })
}

// Shows HOW we got here: after signing in, the login page must be REPLACED in
// history (not pushed), or Back would return a signed-in user to the login form.
function Dashboard() {
  return <div data-nav={useNavigationType()}>the dashboard</div>
}

const pages = (
  <Routes>
    <Route path="/login" element={<Login />} />
    <Route path="/register" element={<Register />} />
    <Route path="/dashboard" element={<Dashboard />} />
  </Routes>
)

describe("Login", () => {
  const fill = async (email = "ada@example.com", password = "hunter2-hunter2") => {
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("Email"), email)
    await user.type(screen.getByLabelText("Password"), password)
    return user
  }

  it("signs in with what was typed and lands on the dashboard, replacing the login page in history", async () => {
    const login = vi.fn().mockResolvedValue(undefined)
    renderApp(pages, { route: "/login", auth: authValue({ login, user: null }) })
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /sign in/i }))
    expect(login).toHaveBeenCalledWith("ada@example.com", "hunter2-hunter2")
    expect(await screen.findByText("the dashboard")).toHaveAttribute("data-nav", "REPLACE")
  })

  it("shows the server's reason when sign-in fails, and stays on the page", async () => {
    const login = vi.fn().mockRejectedValue(serverError("Incorrect email or password."))
    renderApp(pages, { route: "/login", auth: authValue({ login, user: null }) })
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /sign in/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.")
    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument()
  })

  it("surfaces rate-limit messages verbatim", async () => {
    const message = "Too many failed sign-in attempts for this account. Please try again in 15 minutes."
    renderApp(pages, { route: "/login", auth: authValue({ login: vi.fn().mockRejectedValue(serverError(message, 429)), user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /sign in/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(message)
  })

  it("falls back to a generic message when the failure has no readable reason (e.g. offline)", async () => {
    renderApp(pages, { route: "/login", auth: authValue({ login: vi.fn().mockRejectedValue(new Error("Network Error")), user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /sign in/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't sign in - please try again.")
  })

  it("disables the button and says so while the request is in flight, then recovers", async () => {
    const pending = deferred()
    renderApp(pages, { route: "/login", auth: authValue({ login: vi.fn().mockReturnValue(pending.promise), user: null }) })
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /sign in/i }))
    const busy = screen.getByRole("button", { name: /signing in/i })
    expect(busy).toBeDisabled()
    await act(async () => pending.reject(serverError("nope")))
    expect(await screen.findByRole("button", { name: /^sign in/i })).toBeEnabled()
  })

  it("clears the previous error when you try again", async () => {
    const login = vi.fn().mockRejectedValueOnce(serverError("Incorrect email or password.")).mockResolvedValue(undefined)
    renderApp(pages, { route: "/login", auth: authValue({ login, user: null }) })
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /sign in/i }))
    await screen.findByRole("alert")
    await user.click(screen.getByRole("button", { name: /sign in/i }))
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument())
  })

  it("requires both fields, and the password can be shown and hidden", async () => {
    renderApp(pages, { route: "/login", auth: authValue({ user: null }) })
    expect(screen.getByLabelText("Email")).toBeRequired()
    expect(screen.getByLabelText("Password")).toBeRequired()
    const password = screen.getByLabelText("Password")
    expect(password).toHaveAttribute("type", "password")
    await userEvent.setup().click(screen.getByRole("button", { name: "Show password" }))
    expect(password).toHaveAttribute("type", "text")
    await userEvent.setup().click(screen.getByRole("button", { name: "Hide password" }))
    expect(password).toHaveAttribute("type", "password")
  })

  it("links to the password reset page", async () => {
    renderApp(
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/forgot-password" element={<div>the reset request page</div>} />
      </Routes>,
      { route: "/login", auth: authValue({ user: null }) },
    )
    await userEvent.setup().click(screen.getByRole("link", { name: "Forgot password?" }))
    expect(await screen.findByText("the reset request page")).toBeInTheDocument()
  })

  it("sets the tab title and links to registration", async () => {
    renderApp(pages, { route: "/login", auth: authValue({ user: null }) })
    expect(document.title).toBe("Sign in - FlyScout")
    await userEvent.setup().click(screen.getByRole("link", { name: "Create one" }))
    expect(await screen.findByRole("heading", { name: "Create your account" })).toBeInTheDocument()
  })
})

describe("Register", () => {
  const fill = async () => {
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("Name"), "Ada Lovelace")
    await user.type(screen.getByLabelText("Email"), "ada@example.com")
    await user.type(screen.getByLabelText("Password"), "correct-horse-battery")
    return user
  }

  it("creates the account from all three fields and lands on the dashboard", async () => {
    const register = vi.fn().mockResolvedValue(undefined)
    renderApp(pages, { route: "/register", auth: authValue({ register, user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /^create account/i }))
    expect(register).toHaveBeenCalledWith("Ada Lovelace", "ada@example.com", "correct-horse-battery")
    expect(await screen.findByText("the dashboard")).toHaveAttribute("data-nav", "REPLACE")
  })

  it("tells the new user where the confirmation link went, so the banner isn't the first they hear of it", async () => {
    renderApp(pages, { route: "/register", auth: authValue({ register: vi.fn().mockResolvedValue(undefined), user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /^create account/i }))
    expect(await screen.findByText("Welcome! We sent a confirmation link to ada@example.com.")).toBeInTheDocument()
  })

  it("says nothing about an email when sign-up fails", async () => {
    renderApp(pages, { route: "/register", auth: authValue({ register: vi.fn().mockRejectedValue(serverError("nope", 409)), user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /^create account/i }))
    await screen.findByRole("alert")
    expect(screen.queryByText(/confirmation link/)).not.toBeInTheDocument()
  })

  it("says when the email is already taken", async () => {
    const register = vi.fn().mockRejectedValue(serverError("An account with this email already exists.", 409))
    renderApp(pages, { route: "/register", auth: authValue({ register, user: null }) })
    await (await fill()).click(screen.getByRole("button", { name: /^create account/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("An account with this email already exists.")
  })

  it("falls back to a generic message otherwise, and the sign-up limit message is shown as-is", async () => {
    const register = vi.fn().mockRejectedValueOnce(new Error("boom")).mockRejectedValueOnce(serverError("Too many sign-ups from this network. Please try again in 60 minutes.", 429))
    renderApp(pages, { route: "/register", auth: authValue({ register, user: null }) })
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /^create account/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't create your account - please try again.")
    await user.click(screen.getByRole("button", { name: /^create account/i }))
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Too many sign-ups"))
  })

  it("shows progress while creating, requires every field, sets the title and links back to sign-in", async () => {
    const pending = deferred()
    renderApp(pages, { route: "/register", auth: authValue({ register: vi.fn().mockReturnValue(pending.promise), user: null }) })
    for (const label of ["Name", "Email", "Password"]) expect(screen.getByLabelText(label)).toBeRequired()
    expect(document.title).toBe("Create your account - FlyScout")
    const user = await fill()
    await user.click(screen.getByRole("button", { name: /^create account/i }))
    expect(screen.getByRole("button", { name: /creating/i })).toBeDisabled()
    await act(async () => pending.resolve())
    expect(await screen.findByText("the dashboard")).toBeInTheDocument()
  })

  it("links back to sign-in", async () => {
    renderApp(pages, { route: "/register", auth: authValue({ user: null }) })
    await userEvent.setup().click(screen.getByRole("link", { name: /sign in/i }))
    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument()
  })
})
