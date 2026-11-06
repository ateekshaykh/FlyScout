import { screen, waitFor } from "@testing-library/react"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { StrictMode } from "react"
import { Route, Routes } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { authValue, deferred, renderApp } from "@/test/utils"

import VerifyEmail from "./VerifyEmail"

const verify = vi.hoisted(() => vi.fn())
const confirmChange = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  verifyEmail: verify,
  confirmEmailChange: confirmChange,
}))

beforeEach(() => {
  verify.mockReset()
  confirmChange.mockReset()
})

function mount(route: string, auth = authValue({ user: null })) {
  return renderApp(
    <Routes>
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/confirm-email-change" element={<VerifyEmail kind="change" />} />
    </Routes>,
    { route, auth },
  )
}

describe("VerifyEmail", () => {
  it("redeems the token from the link's fragment and says so", async () => {
    const pending = deferred()
    verify.mockReturnValue(pending.promise)
    mount("/verify-email#token=abc-123")
    expect(screen.getByRole("status")).toHaveTextContent("Confirming your email")
    pending.resolve()
    expect(await screen.findByRole("heading", { name: "Email confirmed" })).toBeInTheDocument()
    expect(verify).toHaveBeenCalledWith("abc-123")
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login")
  })

  it("spends the single-use token only once, even when React runs effects twice", async () => {
    verify.mockResolvedValue({})
    renderApp(
      <StrictMode>
        <Routes>
          <Route path="/verify-email" element={<VerifyEmail />} />
        </Routes>
      </StrictMode>,
      { route: "/verify-email#token=t", auth: authValue({ user: null }) },
    )
    await screen.findByRole("heading", { name: "Email confirmed" })
    expect(verify).toHaveBeenCalledTimes(1)
  })

  it("refreshes a signed-in user so the banner disappears, and sends them to the app", async () => {
    verify.mockResolvedValue({})
    const refreshUser = vi.fn().mockResolvedValue(undefined)
    mount("/verify-email#token=t", authValue({ refreshUser }))
    await screen.findByRole("heading", { name: "Email confirmed" })
    expect(refreshUser).toHaveBeenCalled()
    expect(screen.getByRole("link", { name: "Continue to FlyScout" })).toHaveAttribute("href", "/dashboard")
  })

  it("still reports success if refreshing the signed-in profile fails - the email IS verified", async () => {
    verify.mockResolvedValue({})
    mount("/verify-email#token=t", authValue({ refreshUser: vi.fn().mockRejectedValue(new Error("offline")) }))
    expect(await screen.findByRole("heading", { name: "Email confirmed" })).toBeInTheDocument()
  })

  it("shows the server's reason for a dead link", async () => {
    verify.mockRejectedValue(
      new AxiosError("x", "400", undefined, null, {
        data: { detail: "This link is invalid or has expired." },
        status: 400,
        statusText: "",
        headers: {},
        config: {} as InternalAxiosRequestConfig,
      }),
    )
    mount("/verify-email#token=old")
    expect(await screen.findByRole("alert")).toHaveTextContent("This link is invalid or has expired.")
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login")
  })

  it("falls back to a generic message when the failure has no reason, and points a signed-in user back to the app", async () => {
    verify.mockRejectedValue(new Error("network"))
    mount("/verify-email#token=t", authValue())
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't confirm your email - please try again.")
    expect(screen.getByRole("link", { name: "Back to FlyScout" })).toHaveAttribute("href", "/dashboard")
  })

  it("explains a link with no token in it, without calling the server", async () => {
    mount("/verify-email")
    expect(screen.getByRole("alert")).toHaveTextContent("This link is incomplete")
    await waitFor(() => expect(verify).not.toHaveBeenCalled())
  })
})

describe("VerifyEmail as the email-change page", () => {
  it("redeems the change link (not the verification one) and says the address was updated", async () => {
    confirmChange.mockResolvedValue({})
    mount("/confirm-email-change#token=chg-1")
    expect(await screen.findByRole("heading", { name: "Email address updated" })).toBeInTheDocument()
    expect(confirmChange).toHaveBeenCalledWith("chg-1")
    expect(verify).not.toHaveBeenCalled()
    expect(document.title).toBe("Confirm your new email - FlyScout")
    expect(screen.getByText(/sign in with it from now on/)).toBeInTheDocument()
  })

  it("shows the server's reason - such as the address being taken - and how to retry", async () => {
    confirmChange.mockRejectedValue(
      new AxiosError("x", "409", undefined, null, {
        data: { detail: "That email address now belongs to another account." },
        status: 409,
        statusText: "",
        headers: {},
        config: {} as InternalAxiosRequestConfig,
      }),
    )
    mount("/confirm-email-change#token=chg-1")
    expect(await screen.findByRole("heading", { name: "Couldn't update your email" })).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("now belongs to another account")
    expect(screen.getByText("Sign in and start the change again to get a fresh link.")).toBeInTheDocument()
  })
})
