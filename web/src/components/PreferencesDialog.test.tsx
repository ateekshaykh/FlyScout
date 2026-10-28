import { act, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AxiosError, type InternalAxiosRequestConfig } from "axios"
import { beforeEach, describe, expect, it, vi } from "vitest"

import type { UserPreferences } from "@/lib/api"
import { deferred, renderApp } from "@/test/utils"

import { PreferencesDialog } from "./PreferencesDialog"

const api = vi.hoisted(() => ({ getPreferences: vi.fn(), updatePreferences: vi.fn() }))
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }))

const EMPTY: UserPreferences = { max_stops: null, preferred_cabin: null, preferred_airlines: [], avoided_airlines: [], max_price: null, notes: null }
const SAVED: UserPreferences = {
  max_stops: 2,
  preferred_cabin: "business",
  preferred_airlines: ["6E", "UK"],
  avoided_airlines: ["SG"],
  max_price: 40000,
  notes: "window seat",
}

function mount(open = true) {
  const onOpenChange = vi.fn()
  const view = renderApp(<PreferencesDialog open={open} onOpenChange={onOpenChange} />)
  return { ...view, onOpenChange }
}

const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement
/** Resolves once the dialog has finished loading its values (the fields enable). */
const loaded = () => waitFor(() => expect(field("Stops")).toBeEnabled())

beforeEach(() => {
  api.getPreferences.mockReset().mockResolvedValue(EMPTY)
  api.updatePreferences.mockReset().mockImplementation(async (p: UserPreferences) => p)
})

describe("loading", () => {
  it("fetches the saved preferences each time it opens and fills the form", async () => {
    api.getPreferences.mockResolvedValue(SAVED)
    mount()
    await loaded()
    expect(field("Stops")).toHaveValue("2")
    expect(field("Cabin class")).toHaveValue("business")
    expect(field("Preferred airlines")).toHaveValue("6E, UK")
    expect(field("Airlines to avoid")).toHaveValue("SG")
    expect(field("Maximum price")).toHaveValue(40000)
    expect(field("Other notes")).toHaveValue("window seat")
    expect(api.getPreferences).toHaveBeenCalledTimes(1)
  })

  it("shows empty defaults when nothing is saved", async () => {
    mount()
    await loaded()
    expect(field("Stops")).toHaveValue("")
    expect(field("Maximum price")).toHaveValue(null)
  })

  it("disables the form and Save while loading", async () => {
    const pending = deferred<UserPreferences>()
    api.getPreferences.mockReturnValue(pending.promise)
    mount()
    expect(await screen.findByRole("button", { name: "Save" })).toBeDisabled()
    expect(field("Stops")).toBeDisabled()
    await act(async () => pending.resolve(EMPTY))
    await loaded()
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled()
  })

  it("says when the preferences can't be loaded", async () => {
    api.getPreferences.mockRejectedValue(new Error("500"))
    mount()
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load your preferences - please try again.")
  })

  it("renders nothing, and fetches nothing, while closed", () => {
    mount(false)
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(api.getPreferences).not.toHaveBeenCalled()
  })

  it("re-fetches on the next open, so changes the agent made in chat show up", async () => {
    const view = mount()
    await loaded()
    view.rerender(<PreferencesDialog open={false} onOpenChange={view.onOpenChange} />)
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    api.getPreferences.mockResolvedValue({ ...EMPTY, max_stops: 1 })
    view.rerender(<PreferencesDialog open onOpenChange={view.onOpenChange} />)
    await waitFor(() => expect(field("Stops")).toHaveValue("1"))
    expect(api.getPreferences).toHaveBeenCalledTimes(2)
  })
})

describe("saving", () => {
  it("sends every field, with airlines upper-cased, trimmed and blank entries dropped", async () => {
    const { onOpenChange } = mount()
    await loaded()
    const user = userEvent.setup()
    await user.selectOptions(field("Stops"), "1")
    await user.selectOptions(field("Cabin class"), "premium_economy")
    await user.type(field("Preferred airlines"), " 6e ,uk,, ")
    await user.type(field("Airlines to avoid"), "sg")
    await user.type(field("Maximum price"), "55000")
    await user.type(field("Other notes"), "vegetarian meal")
    await user.click(screen.getByRole("button", { name: "Save" }))

    expect(api.updatePreferences).toHaveBeenCalledWith({
      max_stops: 1,
      preferred_cabin: "premium_economy",
      preferred_airlines: ["6E", "UK"],
      avoided_airlines: ["SG"],
      max_price: 55000,
      notes: "vegetarian meal",
    })
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(await screen.findByText("Preferences saved")).toBeInTheDocument()
  })

  it("blank fields are sent as 'no preference' - the only way to actually clear one", async () => {
    api.getPreferences.mockResolvedValue(SAVED)
    mount()
    await loaded()
    const user = userEvent.setup()
    await user.selectOptions(field("Stops"), "")
    await user.selectOptions(field("Cabin class"), "")
    await user.clear(field("Preferred airlines"))
    await user.clear(field("Airlines to avoid"))
    await user.clear(field("Maximum price"))
    await user.clear(field("Other notes"))
    await user.click(screen.getByRole("button", { name: "Save" }))
    expect(api.updatePreferences).toHaveBeenCalledWith(EMPTY)
  })

  it("shows the server's reason on failure and stays open", async () => {
    api.updatePreferences.mockRejectedValue(
      new AxiosError("x", "422", undefined, null, { data: { detail: "Maximum price must be positive." }, status: 422, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig }),
    )
    const { onOpenChange } = mount()
    await loaded()
    await userEvent.setup().click(screen.getByRole("button", { name: "Save" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Maximum price must be positive.")
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
  })

  it("falls back to a generic message when the failure has no reason", async () => {
    api.updatePreferences.mockRejectedValue(new Error("offline"))
    mount()
    await loaded()
    await userEvent.setup().click(screen.getByRole("button", { name: "Save" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save your preferences - please try again.")
  })

  it("shows progress while saving", async () => {
    const pending = deferred<UserPreferences>()
    api.updatePreferences.mockReturnValue(pending.promise)
    mount()
    await loaded()
    await userEvent.setup().click(screen.getByRole("button", { name: "Save" }))
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled()
    await act(async () => pending.resolve(EMPTY))
  })

  it("Cancel closes without saving", async () => {
    const { onOpenChange } = mount()
    await loaded()
    await userEvent.setup().click(screen.getByRole("button", { name: "Cancel" }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(api.updatePreferences).not.toHaveBeenCalled()
  })

  it("explains that preferences are never applied on their own", async () => {
    mount()
    expect(await screen.findByText(/Never applied automatically/)).toBeInTheDocument()
  })
})
