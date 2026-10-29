import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { ADA, authValue, deferred, renderApp } from "@/test/utils"

import { VerifyEmailBanner } from "./VerifyEmailBanner"

const resend = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  resendVerificationEmail: resend,
}))

beforeEach(() => {
  resend.mockReset()
})

describe("VerifyEmailBanner", () => {
  it("asks an unverified user to confirm the address it emailed", () => {
    renderApp(<VerifyEmailBanner />)
    expect(screen.getByRole("status")).toHaveTextContent("Please confirm your email address")
    expect(screen.getByRole("status")).toHaveTextContent("ada@example.com")
  })

  it("stays out of the way once verified, or when signed out", () => {
    const { rerender } = renderApp(<VerifyEmailBanner />, { auth: authValue({ user: { ...ADA, email_verified: true } }) })
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
    rerender(<VerifyEmailBanner />)
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
    renderApp(<VerifyEmailBanner />, { auth: authValue({ user: null }) })
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("checks with the server once, in case the link was opened elsewhere - and survives that failing", async () => {
    const refreshUser = vi.fn().mockRejectedValue(new Error("offline"))
    renderApp(<VerifyEmailBanner />, { auth: authValue({ refreshUser }) })
    await waitFor(() => expect(refreshUser).toHaveBeenCalledTimes(1))
    expect(screen.getByRole("status")).toBeInTheDocument()
  })

  it("doesn't bother the server for a user who is already verified", () => {
    const refreshUser = vi.fn()
    renderApp(<VerifyEmailBanner />, { auth: authValue({ user: { ...ADA, email_verified: true }, refreshUser }) })
    expect(refreshUser).not.toHaveBeenCalled()
  })

  it("resends the email and confirms with a toast, disabling the button while it's in flight", async () => {
    const pending = deferred()
    resend.mockReturnValue(pending.promise)
    renderApp(<VerifyEmailBanner />)
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: "Resend email" }))
    expect(screen.getByRole("button", { name: "Sending…" })).toBeDisabled()
    pending.resolve()
    expect(await screen.findByText("Verification email sent")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Resend email" })).toBeEnabled()
  })

  it("shows the server's reason when resending fails (e.g. rate limited)", async () => {
    resend.mockRejectedValue(
      new AxiosError("x", "429", undefined, null, {
        data: { detail: "A verification email was sent recently. Please try again in 40 minutes." },
        status: 429,
        statusText: "",
        headers: {},
        config: {} as InternalAxiosRequestConfig,
      }),
    )
    renderApp(<VerifyEmailBanner />)
    await userEvent.setup().click(screen.getByRole("button", { name: "Resend email" }))
    expect(await screen.findByText(/sent recently/)).toBeInTheDocument()
  })

  it("falls back to a generic message when the failure has no reason", async () => {
    resend.mockImplementation(() => Promise.reject(new Error("network")))
    renderApp(<VerifyEmailBanner />)
    await userEvent.setup().click(screen.getByRole("button", { name: "Resend email" }))
    expect(await screen.findByText("Couldn't send the email - please try again.")).toBeInTheDocument()
  })
})
