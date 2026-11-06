import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { authValue, deferred, renderApp } from "@/test/utils"

const changeEmailApi = vi.hoisted(() => ({ requestEmailChange: vi.fn() }))
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...changeEmailApi }))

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

  describe("Change email", () => {
    const reveal = async () => {
      const user = userEvent.setup()
      await user.click(await screen.findByRole("button", { name: "Change email" }))
      return user
    }
    const send = () => screen.getByRole("button", { name: "Send confirmation link" })
    const fill = async (user: ReturnType<typeof userEvent.setup>, email = "grace@example.com", password = "hunter2-hunter2") => {
      await user.type(screen.getByLabelText("New email"), email)
      await user.type(screen.getByLabelText("Your password"), password)
    }
    beforeEach(() => {
      changeEmailApi.requestEmailChange.mockReset()
    })

    it("shows the current address, and stays collapsed (nothing sent) until asked", async () => {
      mount()
      expect(await screen.findByText("ada@example.com")).toBeInTheDocument()
      expect(screen.queryByLabelText("New email")).not.toBeInTheDocument()
      const user = await reveal()
      expect(send()).toBeDisabled()
      await user.type(screen.getByLabelText("New email"), "grace@example.com")
      expect(send()).toBeDisabled() // still no password
      expect(changeEmailApi.requestEmailChange).not.toHaveBeenCalled()
    })

    it("asks with the new address and password, then says where the link went without promising the address was free", async () => {
      changeEmailApi.requestEmailChange.mockResolvedValue(undefined)
      mount()
      const user = await reveal()
      await fill(user)
      await user.click(send())
      expect(changeEmailApi.requestEmailChange).toHaveBeenCalledWith("grace@example.com", "hunter2-hunter2")
      const status = await screen.findByRole("status")
      expect(status).toHaveTextContent("If that address is free, we've sent a link to grace@example.com")
      expect(status).toHaveTextContent("you keep signing in with the current one")
      await user.click(screen.getByRole("button", { name: "Done" }))
      expect(await screen.findByRole("button", { name: "Change email" })).toBeInTheDocument()
    })

    it("Enter in the password box sends, and does not also submit the profile form", async () => {
      changeEmailApi.requestEmailChange.mockResolvedValue(undefined)
      const updateName = vi.fn()
      mount({ auth: authValue({ updateName }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("New email"), "grace@example.com")
      await user.type(screen.getByLabelText("Your password"), "hunter2-hunter2{Enter}")
      expect(changeEmailApi.requestEmailChange).toHaveBeenCalledWith("grace@example.com", "hunter2-hunter2")
      expect(updateName).not.toHaveBeenCalled()
    })

    it("Enter before both fields are filled does nothing", async () => {
      mount()
      const user = await reveal()
      await user.type(screen.getByLabelText("Your password"), "{Enter}")
      expect(changeEmailApi.requestEmailChange).not.toHaveBeenCalled()
    })

    it("says so while sending", async () => {
      const pending = deferred()
      changeEmailApi.requestEmailChange.mockReturnValue(pending.promise)
      mount()
      const user = await reveal()
      await fill(user)
      await user.click(send())
      expect(screen.getByRole("button", { name: "Sending…" })).toBeDisabled()
      await act(async () => pending.resolve())
    })

    it("shows the server's reason, such as a wrong password, and keeps what was typed", async () => {
      changeEmailApi.requestEmailChange.mockRejectedValue(
        new AxiosError("x", "403", undefined, null, { data: { detail: "Incorrect password." }, status: 403, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig }),
      )
      mount()
      const user = await reveal()
      await fill(user)
      await user.click(send())
      expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect password.")
      expect(screen.getByLabelText("New email")).toHaveValue("grace@example.com")
    })

    it("falls back to a generic message when the failure has no reason", async () => {
      changeEmailApi.requestEmailChange.mockRejectedValue(new Error("offline"))
      mount()
      const user = await reveal()
      await fill(user)
      await user.click(send())
      expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't start the change - please try again.")
    })

    it("Never mind backs out and forgets what was typed", async () => {
      mount()
      const user = await reveal()
      await fill(user)
      await user.click(screen.getByRole("button", { name: "Never mind" }))
      await user.click(await screen.findByRole("button", { name: "Change email" }))
      expect(screen.getByLabelText("New email")).toHaveValue("")
    })
  })

  describe("Change password", () => {
    const reveal = async () => {
      const user = userEvent.setup()
      await user.click(await screen.findByRole("button", { name: "Change password" }))
      return user
    }
    const fillBoth = async (user: ReturnType<typeof userEvent.setup>, current = "old-pw-old", next = "new-pw-new") => {
      await user.type(screen.getByLabelText("Current password"), current)
      await user.type(screen.getByLabelText("New password"), next)
    }
    const save = () => screen.getByRole("button", { name: "Update password" })

    it("stays collapsed until asked, and won't save without both fields (8+ characters for the new one)", async () => {
      const changePassword = vi.fn()
      mount({ auth: authValue({ changePassword }) })
      await screen.findByRole("button", { name: "Change password" })
      expect(screen.queryByLabelText("Current password")).not.toBeInTheDocument()
      const user = await reveal()
      expect(save()).toBeDisabled()
      await fillBoth(user, "old-pw-old", "short")
      expect(save()).toBeDisabled()
      expect(changePassword).not.toHaveBeenCalled()
    })

    it("changes the password, collapses, and says the other devices were signed out", async () => {
      const changePassword = vi.fn().mockResolvedValue(undefined)
      mount({ auth: authValue({ changePassword }) })
      const user = await reveal()
      await fillBoth(user)
      await user.click(save())
      expect(changePassword).toHaveBeenCalledWith("old-pw-old", "new-pw-new")
      expect(await screen.findByText("Password changed - your other devices were signed out")).toBeInTheDocument()
      expect(screen.queryByLabelText("Current password")).not.toBeInTheDocument()
    })

    it("Enter in the new-password box saves, and does not also submit the profile form", async () => {
      const changePassword = vi.fn().mockResolvedValue(undefined)
      const updateName = vi.fn()
      mount({ auth: authValue({ changePassword, updateName }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Current password"), "old-pw-old")
      await user.type(screen.getByLabelText("New password"), "new-pw-new{Enter}")
      expect(changePassword).toHaveBeenCalledWith("old-pw-old", "new-pw-new")
      expect(updateName).not.toHaveBeenCalled()
    })

    it("Enter before the fields are valid does nothing", async () => {
      const changePassword = vi.fn()
      mount({ auth: authValue({ changePassword }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("New password"), "{Enter}")
      expect(changePassword).not.toHaveBeenCalled()
    })

    it("says so while saving", async () => {
      const pending = deferred()
      mount({ auth: authValue({ changePassword: vi.fn().mockReturnValue(pending.promise) }) })
      const user = await reveal()
      await fillBoth(user)
      await user.click(save())
      expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled()
      await act(async () => pending.resolve())
    })

    it("shows the server's reason for a wrong current password and keeps what was typed", async () => {
      const changePassword = vi.fn().mockRejectedValue(
        new AxiosError("x", "403", undefined, null, { data: { detail: "Incorrect current password." }, status: 403, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig }),
      )
      mount({ auth: authValue({ changePassword }) })
      const user = await reveal()
      await fillBoth(user)
      await user.click(save())
      expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect current password.")
      expect(screen.getByLabelText("New password")).toHaveValue("new-pw-new")
    })

    it("falls back to a generic message when the failure has no reason", async () => {
      mount({ auth: authValue({ changePassword: vi.fn().mockRejectedValue(new Error("offline")) }) })
      const user = await reveal()
      await fillBoth(user)
      await user.click(save())
      expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't change your password - please try again.")
    })

    it("Never mind backs out and forgets what was typed", async () => {
      mount()
      const user = await reveal()
      await fillBoth(user)
      await user.click(screen.getByRole("button", { name: "Never mind" }))
      await user.click(await screen.findByRole("button", { name: "Change password" }))
      expect(screen.getByLabelText("Current password")).toHaveValue("")
    })
  })

  describe("Delete account", () => {
    const reveal = async () => {
      const user = userEvent.setup()
      await user.click(await screen.findByRole("button", { name: "Delete account" }))
      return user
    }
    const confirmButton = () => screen.getByRole("button", { name: "Permanently delete my account" })

    it("is a two-step action: nothing is asked or deleted until it's revealed and a password is typed", async () => {
      const deleteAccount = vi.fn().mockResolvedValue(undefined)
      mount({ auth: authValue({ deleteAccount }) })
      expect(await screen.findByText(/This can't be undone/)).toBeInTheDocument()
      expect(screen.queryByLabelText("Confirm with your password")).not.toBeInTheDocument()
      await reveal()
      expect(confirmButton()).toBeDisabled() // no password yet
      expect(deleteAccount).not.toHaveBeenCalled()
    })

    it("deletes with the typed password, and confirms with a toast", async () => {
      const deleteAccount = vi.fn().mockResolvedValue(undefined)
      mount({ auth: authValue({ deleteAccount }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "hunter2-hunter2")
      await user.click(confirmButton())
      expect(deleteAccount).toHaveBeenCalledWith("hunter2-hunter2")
      expect(await screen.findByText("Your account has been deleted")).toBeInTheDocument()
    })

    it("Enter in the password box deletes, and does not also submit the profile form", async () => {
      const deleteAccount = vi.fn().mockResolvedValue(undefined)
      const updateName = vi.fn()
      mount({ auth: authValue({ deleteAccount, updateName }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "hunter2-hunter2{Enter}")
      expect(deleteAccount).toHaveBeenCalledWith("hunter2-hunter2")
      expect(updateName).not.toHaveBeenCalled()
    })

    it("Enter with nothing typed does nothing", async () => {
      const deleteAccount = vi.fn()
      mount({ auth: authValue({ deleteAccount }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "{Enter}")
      expect(deleteAccount).not.toHaveBeenCalled()
    })

    it("says so while deleting, and can't be double-submitted", async () => {
      const pending = deferred()
      const deleteAccount = vi.fn().mockReturnValue(pending.promise)
      mount({ auth: authValue({ deleteAccount }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "pw-pw-pw-pw")
      await user.click(confirmButton())
      expect(screen.getByRole("button", { name: "Deleting…" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Keep my account" })).toBeDisabled()
      await act(async () => pending.resolve())
    })

    it("shows the server's reason for a wrong password and stays put, so it can be retried", async () => {
      const deleteAccount = vi.fn().mockRejectedValue(
        new AxiosError("x", "403", undefined, null, { data: { detail: "Incorrect password." }, status: 403, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig }),
      )
      mount({ auth: authValue({ deleteAccount }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "nope")
      await user.click(confirmButton())
      expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect password.")
      expect(confirmButton()).toBeEnabled()
      expect(screen.queryByText("Your account has been deleted")).not.toBeInTheDocument()
    })

    it("falls back to a generic message when the failure has no reason", async () => {
      mount({ auth: authValue({ deleteAccount: vi.fn().mockRejectedValue(new Error("offline")) }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "pw")
      await user.click(confirmButton())
      expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't delete your account - please try again.")
    })

    it("'Keep my account' backs out and forgets the typed password and any error", async () => {
      mount({ auth: authValue({ deleteAccount: vi.fn().mockRejectedValue(new Error("offline")) }) })
      const user = await reveal()
      await user.type(screen.getByLabelText("Confirm with your password"), "pw")
      await user.click(confirmButton())
      await screen.findByRole("alert")
      await user.click(screen.getByRole("button", { name: "Keep my account" }))
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      await user.click(screen.getByRole("button", { name: "Delete account" }))
      expect(screen.getByLabelText("Confirm with your password")).toHaveValue("")
    })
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
