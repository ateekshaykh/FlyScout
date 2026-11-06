import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from "axios"
import { afterEach, beforeEach, describe, expect, it } from "vitest"

import {
  API_BASE_URL,
  api,
  changePasswordRequest,
  confirmEmailChange,
  deleteAccountWithPassword,
  deleteChat,
  getChatMessages,
  getMe,
  getPreferences,
  getWsTicket,
  listChats,
  loginUser,
  logoutAllDevices,
  logoutThisDevice,
  registerUser,
  requestEmailChange,
  requestPasswordReset,
  resetPassword,
  resendVerificationEmail,
  updatePreferences,
  updateProfileName,
  verifyEmail,
} from "./api"

type Seen = { method?: string; url?: string; data?: unknown; auth?: string }
let seen: Seen[]
let reply: unknown
const originalAdapter = api.defaults.adapter

beforeEach(() => {
  seen = []
  reply = {}
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const auth = config.headers?.Authorization
    seen.push({
      method: config.method,
      url: config.url,
      data: typeof config.data === "string" ? JSON.parse(config.data) : config.data,
      auth: typeof auth === "string" ? auth : undefined,
    })
    return { data: reply, status: 200, statusText: "OK", headers: {}, config }
  }
  api.defaults.adapter = adapter
})

afterEach(() => {
  api.defaults.adapter = originalAdapter
})

describe("the API client", () => {
  it("talks to the configured backend (the local one by default)", () => {
    expect(API_BASE_URL).toMatch(/^https?:\/\//)
    expect(api.defaults.baseURL).toBe(API_BASE_URL)
  })

  it("registers, signs in and renames through the auth endpoints", async () => {
    reply = { access_token: "t", token_type: "bearer", user: { id: "u", name: "Ada", email: "a@example.com" } }
    expect((await registerUser("Ada", "a@example.com", "pw-pw-pw-pw")).access_token).toBe("t")
    await loginUser("a@example.com", "pw-pw-pw-pw")
    await updateProfileName("Ada B.")
    expect(seen).toEqual([
      { method: "post", url: "/api/auth/register", data: { name: "Ada", email: "a@example.com", password: "pw-pw-pw-pw" } },
      { method: "post", url: "/api/auth/login", data: { email: "a@example.com", password: "pw-pw-pw-pw" } },
      { method: "patch", url: "/api/auth/me", data: { name: "Ada B." } },
    ])
  })

  it("reads the current user, redeems an emailed verification token and asks for a fresh link", async () => {
    reply = { id: "u", name: "Ada", email: "a@example.com", email_verified: true }
    expect(await getMe()).toEqual(reply)
    expect(await verifyEmail("tok")).toEqual(reply)
    await resendVerificationEmail()
    expect(seen).toEqual([
      { method: "get", url: "/api/auth/me" },
      { method: "post", url: "/api/auth/verify-email", data: { token: "tok" } },
      { method: "post", url: "/api/auth/resend-verification" },
    ])
  })

  it("asks for a reset link, and sets the new password with the emailed token", async () => {
    await requestPasswordReset("a@example.com")
    await resetPassword("tok", "new-passphrase")
    expect(seen).toEqual([
      { method: "post", url: "/api/auth/forgot-password", data: { email: "a@example.com" } },
      { method: "post", url: "/api/auth/reset-password", data: { token: "tok", password: "new-passphrase" } },
    ])
  })

  it("asks for an email change with the password, and redeems the link sent to the new address", async () => {
    reply = { id: "u", name: "Ada", email: "g@example.com", email_verified: true }
    await requestEmailChange("g@example.com", "pw-pw-pw-pw")
    expect(await confirmEmailChange("tok")).toEqual(reply)
    expect(seen).toEqual([
      { method: "post", url: "/api/auth/change-email", data: { new_email: "g@example.com", password: "pw-pw-pw-pw" } },
      { method: "post", url: "/api/auth/confirm-email-change", data: { token: "tok" } },
    ])
  })

  it("changes the password with the current one and returns the fresh session", async () => {
    reply = { access_token: "t2", token_type: "bearer", user: { id: "u", name: "Ada", email: "a@example.com" } }
    expect((await changePasswordRequest("old-pw-old", "new-pw-new")).access_token).toBe("t2")
    expect(seen).toEqual([
      { method: "post", url: "/api/auth/change-password", data: { current_password: "old-pw-old", new_password: "new-pw-new" } },
    ])
  })

  it("deletes the account by re-sending the password", async () => {
    await deleteAccountWithPassword("pw-pw-pw-pw")
    expect(seen).toEqual([{ method: "post", url: "/api/auth/delete-account", data: { password: "pw-pw-pw-pw" } }])
  })

  it("asks for a single-use WebSocket ticket and returns just the ticket", async () => {
    reply = { ticket: "abc123" }
    expect(await getWsTicket()).toBe("abc123")
    expect(seen).toEqual([{ method: "post", url: "/api/auth/ws-ticket" }])
  })

  it("signs out of all devices, or just this one with the token passed explicitly", async () => {
    await logoutAllDevices()
    await logoutThisDevice("tok-9")
    expect(seen).toEqual([
      expect.objectContaining({ method: "post", url: "/api/auth/logout-all" }),
      expect.objectContaining({ method: "post", url: "/api/auth/logout", auth: "Bearer tok-9" }),
    ])
  })

  it("lists, reads and deletes chats", async () => {
    reply = [{ id: "c1", title: "T", updated_at: "now" }]
    expect(await listChats()).toEqual(reply)
    reply = [{ kind: "user", text: "hi", payload: null, tone: null }]
    expect(await getChatMessages("c1")).toEqual(reply)
    await deleteChat("c1")
    expect(seen.map((s) => `${s.method} ${s.url}`)).toEqual(["get /api/chats", "get /api/chats/c1/messages", "delete /api/chats/c1"])
  })

  it("reads preferences, and saves them with a full PUT (so a blank field really clears)", async () => {
    const prefs = { max_stops: null, preferred_cabin: null, preferred_airlines: [], avoided_airlines: [], max_price: null, notes: null }
    reply = prefs
    expect(await getPreferences()).toEqual(prefs)
    expect(await updatePreferences(prefs)).toEqual(prefs)
    expect(seen).toEqual([
      { method: "get", url: "/api/preferences" },
      { method: "put", url: "/api/preferences", data: prefs },
    ])
  })

  it("propagates failures so callers can show them", async () => {
    api.defaults.adapter = async (config) => {
      throw new AxiosError("nope", "500", config)
    }
    await expect(listChats()).rejects.toBeInstanceOf(AxiosError)
  })
})
