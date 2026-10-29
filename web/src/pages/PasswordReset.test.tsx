import { screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { Route, Routes } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { authValue, deferred, renderApp } from "@/test/utils"

import ForgotPassword from "./ForgotPassword"
import ResetPassword from "./ResetPassword"

const api = vi.hoisted(() => ({ requestPasswordReset: vi.fn(), resetPassword: vi.fn() }))
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }))

beforeEach(() => {
  api.requestPasswordReset.mockReset()
  api.resetPassword.mockReset()
})

function serverError(detail: string, status: number) {
  return new AxiosError("failed", String(status), undefined, null, {
    data: { detail },
    status,
    statusText: "",
    headers: {},
    config: {} as InternalAxiosRequestConfig,
  })
}

const pages = (
  <Routes>
    <Route path="/forgot-password" element={<ForgotPassword />} />
    <Route path="/reset-password" element={<ResetPassword />} />
    <Route path="/login" element={<div>the login page</div>} />
  </Routes>
)
const mount = (route: string) => renderApp(pages, { route, auth: authValue({ user: null }) })

describe("ForgotPassword", () => {
  const ask = async (email = "ada@example.com") => {
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("Email"), email)
    await user.click(screen.getByRole("button", { name: /send reset link/i }))
  }

  it("asks for the link and says, without confirming the account exists, that one was sent", async () => {
    api.requestPasswordReset.mockResolvedValue(undefined)
    mount("/forgot-password")
    expect(document.title).toBe("Reset your password - FlyScout")
    await ask()
    expect(api.requestPasswordReset).toHaveBeenCalledWith("ada@example.com")
    const status = await screen.findByRole("status")
    expect(status).toHaveTextContent("Check your email")
    expect(status).toHaveTextContent("If there's a FlyScout account for ada@example.com")
  })

  it("disables the button while the request is in flight", async () => {
    const pending = deferred()
    api.requestPasswordReset.mockReturnValue(pending.promise)
    mount("/forgot-password")
    await ask()
    expect(screen.getByRole("button", { name: /sending/i })).toBeDisabled()
    pending.resolve()
    expect(await screen.findByRole("status")).toBeInTheDocument()
  })

  it("shows the server's reason, such as a rate limit, and lets you retry", async () => {
    api.requestPasswordReset.mockRejectedValue(serverError("A reset email was requested for this address recently. Please try again in 59 minutes.", 429))
    mount("/forgot-password")
    await ask()
    expect(await screen.findByRole("alert")).toHaveTextContent("requested for this address recently")
    expect(screen.getByRole("button", { name: /send reset link/i })).toBeEnabled()
  })

  it("falls back to a generic message when the failure has no reason", async () => {
    api.requestPasswordReset.mockRejectedValue(new Error("Network Error"))
    mount("/forgot-password")
    await ask()
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't send the email - please try again.")
  })

  it("links back to sign in from both states", async () => {
    api.requestPasswordReset.mockResolvedValue(undefined)
    mount("/forgot-password")
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login")
    await ask()
    expect(await screen.findByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/login")
  })
})

describe("ResetPassword", () => {
  const choose = async (password = "a-brand-new-passphrase") => {
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("New password"), password)
    await user.click(screen.getByRole("button", { name: /set new password/i }))
  }

  it("sets the new password using the token from the link's fragment, then points to sign in", async () => {
    api.resetPassword.mockResolvedValue(undefined)
    mount("/reset-password#token=abc-123")
    expect(screen.getByLabelText("New password")).toHaveAttribute("minlength", "8")
    await choose()
    expect(api.resetPassword).toHaveBeenCalledWith("abc-123", "a-brand-new-passphrase")
    expect(await screen.findByRole("heading", { name: "Password updated" })).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole("link", { name: "Sign in" }))
    expect(await screen.findByText("the login page")).toBeInTheDocument()
  })

  it("disables the button while saving", async () => {
    const pending = deferred()
    api.resetPassword.mockReturnValue(pending.promise)
    mount("/reset-password#token=t")
    await choose()
    expect(screen.getByRole("button", { name: /saving/i })).toBeDisabled()
    pending.resolve()
    expect(await screen.findByRole("heading", { name: "Password updated" })).toBeInTheDocument()
  })

  it("shows why a dead link failed and offers a new one", async () => {
    api.resetPassword.mockRejectedValue(serverError("This link is invalid or has expired.", 400))
    mount("/reset-password#token=old")
    await choose()
    expect(await screen.findByRole("alert")).toHaveTextContent("This link is invalid or has expired.")
    expect(screen.getByRole("link", { name: "Get a new link" })).toHaveAttribute("href", "/forgot-password")
    expect(screen.getByLabelText("New password")).toHaveValue("a-brand-new-passphrase") // nothing typed is lost
  })

  it("falls back to a generic message when the failure has no reason", async () => {
    api.resetPassword.mockRejectedValue(new Error("Network Error"))
    mount("/reset-password#token=t")
    await choose()
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't reset your password - please try again.")
  })

  it("explains a link with no token and offers a new one, without a form to submit", () => {
    mount("/reset-password")
    expect(screen.getByRole("alert")).toHaveTextContent("Open the link from your email again")
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Send me a new link" })).toHaveAttribute("href", "/forgot-password")
    expect(api.resetPassword).not.toHaveBeenCalled()
  })
})
