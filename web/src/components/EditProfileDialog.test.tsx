import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { describe, expect, it, vi } from "vitest"

import { authValue, deferred, renderApp } from "@/test/utils"

import { EditProfileDialog } from "./EditProfileDialog"

function mount({ open = true, auth = authValue() } = {}) {
  const onOpenChange = vi.fn()
  const view = renderApp(<EditProfileDialog open={open} onOpenChange={onOpenChange} />, { auth })
  return { ...view, onOpenChange, auth }
}

const nameInput = () => screen.getByLabelText("Name") as HTMLInputElement

describe("EditProfileDialog", () => {
  it("opens with the current name filled in", async () => {
    mount()
    expect(await screen.findByRole("dialog")).toHaveTextContent("Edit profile")
    expect(nameInput()).toHaveValue("Ada Lovelace")
  })

  it("renders nothing while closed", () => {
    mount({ open: false })
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("saves the trimmed name, closes, and confirms with a toast", async () => {
    const updateName = vi.fn().mockResolvedValue(undefined)
    const { onOpenChange } = mount({ auth: authValue({ updateName }) })
    const user = userEvent.setup()
    await user.clear(await screen.findByLabelText("Name"))
    await user.type(nameInput(), "  Ada B.  ")
    await user.click(screen.getByRole("button", { name: "Save" }))
    expect(updateName).toHaveBeenCalledWith("Ada B.")
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(await screen.findByText("Profile updated")).toBeInTheDocument()
  })

  it("won't save a blank or whitespace-only name", async () => {
    const updateName = vi.fn()
    mount({ auth: authValue({ updateName }) })
    const user = userEvent.setup()
    await user.clear(await screen.findByLabelText("Name"))
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled()
    await user.type(nameInput(), "   ")
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled()
    expect(updateName).not.toHaveBeenCalled()
  })

  it("shows a failure and stays open, so nothing typed is lost", async () => {
    const updateName = vi.fn().mockRejectedValue(new Error("offline"))
    const { onOpenChange } = mount({ auth: authValue({ updateName }) })
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText("Name"), "x")
    await user.click(screen.getByRole("button", { name: "Save" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't update your name - please try again.")
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
    expect(nameInput()).toHaveValue("Ada Lovelacex")
  })

  it("shows progress while saving", async () => {
    const pending = deferred()
    mount({ auth: authValue({ updateName: vi.fn().mockReturnValue(pending.promise) }) })
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText("Name"), "!")
    await user.click(screen.getByRole("button", { name: "Save" }))
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled()
    await act(async () => pending.resolve())
  })

  it("Cancel closes without saving", async () => {
    const updateName = vi.fn()
    const { onOpenChange } = mount({ auth: authValue({ updateName }) })
    await userEvent.setup().click(await screen.findByRole("button", { name: "Cancel" }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(updateName).not.toHaveBeenCalled()
  })

  it("starts from the real name again after a cancelled edit (no stale draft)", async () => {
    const view = mount()
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText("Name"), "-junk")
    expect(nameInput()).toHaveValue("Ada Lovelace-junk")

    view.rerender(<EditProfileDialog open={false} onOpenChange={view.onOpenChange} />)
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    view.rerender(<EditProfileDialog open onOpenChange={view.onOpenChange} />)
    expect(await screen.findByLabelText("Name")).toHaveValue("Ada Lovelace")
  })

  describe("Sign out of all devices", () => {
    it("revokes every session via the auth context", async () => {
      const logoutAll = vi.fn().mockResolvedValue(undefined)
      mount({ auth: authValue({ logoutAll }) })
      await userEvent.setup().click(await screen.findByRole("button", { name: "Sign out of all devices" }))
      expect(logoutAll).toHaveBeenCalledTimes(1)
    })

    it("reports a failure and does not pretend it worked", async () => {
      const logoutAll = vi.fn().mockRejectedValue(
        new AxiosError("x", "500", undefined, null, { data: { detail: "Database is busy." }, status: 500, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig }),
      )
      mount({ auth: authValue({ logoutAll }) })
      await userEvent.setup().click(await screen.findByRole("button", { name: "Sign out of all devices" }))
      expect(await screen.findByRole("alert")).toHaveTextContent("Database is busy.")
    })

    it("falls back to a generic message when the failure has no reason", async () => {
      mount({ auth: authValue({ logoutAll: vi.fn().mockRejectedValue(new Error("offline")) }) })
      await userEvent.setup().click(await screen.findByRole("button", { name: "Sign out of all devices" }))
      expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't sign out of all devices - please try again.")
    })
  })
})
