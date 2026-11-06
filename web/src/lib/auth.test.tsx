import { act, render, screen, waitFor } from "@testing-library/react"
import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from "axios"
import { useEffect } from "react"
import { afterEach, beforeEach, describe, expect, it } from "vitest"

import { api, apiErrorMessage } from "./api"
import { AuthProvider } from "./auth"
import { useAuth, type AuthContextValue } from "./auth-context"

const STORAGE_KEY = "flyscout.auth"
const USER = { id: "u-1", name: "Ada", email: "ada@example.com" }

type Call = { method?: string; url?: string; auth?: string }

let calls: Call[]
let respond: (config: InternalAxiosRequestConfig) => { status: number; data?: unknown }
const originalAdapter = api.defaults.adapter

function installAdapter() {
  const adapter: AxiosAdapter = async (config) => {
    const auth = config.headers?.Authorization
    calls.push({ method: config.method, url: config.url, auth: typeof auth === "string" ? auth : undefined })
    const { status, data } = respond(config)
    const response = { data: data ?? {}, status, statusText: "", headers: {}, config }
    if (status >= 400) throw new AxiosError("Request failed", String(status), config, null, response)
    return response
  }
  api.defaults.adapter = adapter
}

// Exposes the live context value to the test body.
const probe: { value: AuthContextValue | null } = { value: null }
const ctx = () => probe.value!
function Probe() {
  const auth = useAuth()
  useEffect(() => {
    probe.value = auth
  })
  return <div data-testid="who">{auth.user ? auth.user.name : "signed out"}</div>
}

function mount() {
  return render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  )
}

beforeEach(() => {
  calls = []
  respond = () => ({ status: 200 })
  installAdapter()
  delete api.defaults.headers.common.Authorization
})

afterEach(() => {
  api.defaults.adapter = originalAdapter
  delete api.defaults.headers.common.Authorization
})

describe("AuthProvider", () => {
  it("starts signed out with no stored session", () => {
    mount()
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
    expect(api.defaults.headers.common.Authorization).toBeUndefined()
  })

  it("restores a stored session on first render and sets the auth header", () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    mount()
    expect(screen.getByTestId("who")).toHaveTextContent("Ada") // no signed-out flash
    expect(ctx().token).toBe("tok-1")
    expect(api.defaults.headers.common.Authorization).toBe("Bearer tok-1")
  })

  it("treats corrupt stored data as signed out", () => {
    localStorage.setItem(STORAGE_KEY, "{not json")
    mount()
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
  })

  it("login stores the session and authorizes later requests", async () => {
    respond = () => ({ status: 200, data: { access_token: "tok-2", token_type: "bearer", user: USER } })
    mount()
    await act(() => ctx().login("ada@example.com", "pw"))
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({ token: "tok-2", user: USER })
    expect(api.defaults.headers.common.Authorization).toBe("Bearer tok-2")
  })

  it("a failed login leaves the user signed out and surfaces the server's message", async () => {
    respond = () => ({ status: 401, data: { detail: "Incorrect email or password." } })
    mount()
    const error = await ctx().login("ada@example.com", "bad").then(
      () => null,
      (e: unknown) => e,
    )
    expect(apiErrorMessage(error, "fallback")).toBe("Incorrect email or password.")
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it("updateName swaps in the returned session", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 200, data: { access_token: "tok-3", token_type: "bearer", user: { ...USER, name: "Ada B." } } })
    mount()
    await act(() => ctx().updateName("Ada B."))
    expect(screen.getByTestId("who")).toHaveTextContent("Ada B.")
    expect(api.defaults.headers.common.Authorization).toBe("Bearer tok-3")
  })

  it("refreshUser re-reads the profile and keeps the same token", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 200, data: { ...USER, email_verified: true } })
    mount()
    await act(() => ctx().refreshUser())
    expect(calls.map((c) => `${c.method} ${c.url} ${c.auth}`)).toEqual(["get /api/auth/me Bearer tok-1"])
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({ token: "tok-1", user: { ...USER, email_verified: true } })
  })

  it("refreshUser while signed out does nothing", async () => {
    mount()
    await act(() => ctx().refreshUser())
    expect(calls).toEqual([])
  })

  it("logout clears the session and the header", () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    mount()
    act(() => ctx().logout())
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(api.defaults.headers.common.Authorization).toBeUndefined()
  })

  it("logout also revokes THIS token on the server, even though the default header is cleared right after", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    mount()
    act(() => ctx().logout())
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toEqual({ method: "post", url: "/api/auth/logout", auth: "Bearer tok-1" })
  })

  it("logout still signs out locally when the server can't be reached", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 500 })
    mount()
    act(() => ctx().logout())
    await waitFor(() => expect(calls).toHaveLength(1)) // the attempt was made...
    expect(screen.getByTestId("who")).toHaveTextContent("signed out") // ...and its failure changed nothing
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it("logout while already signed out makes no request", async () => {
    mount()
    act(() => ctx().logout())
    await new Promise((r) => setTimeout(r, 20))
    expect(calls).toEqual([])
  })

  it("changePassword swaps in the fresh token the server returns, so this device stays signed in", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 200, data: { access_token: "tok-9", token_type: "bearer", user: USER } })
    mount()
    await act(() => ctx().changePassword("old-pw-old", "new-pw-new"))
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
    expect(api.defaults.headers.common.Authorization).toBe("Bearer tok-9")
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!).token).toBe("tok-9")
  })

  it("a refused changePassword (wrong current password) keeps the session untouched", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 403, data: { detail: "Incorrect current password." } })
    mount()
    await expect(ctx().changePassword("wrong", "new-pw-new")).rejects.toBeTruthy()
    expect(api.defaults.headers.common.Authorization).toBe("Bearer tok-1")
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
  })

  it("deleteAccount sends the password, then signs out and forgets the session", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    mount()
    await act(() => ctx().deleteAccount("pw-pw-pw-pw"))
    expect(calls.map((c) => `${c.method} ${c.url} ${c.auth}`)).toEqual(["post /api/auth/delete-account Bearer tok-1"])
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it("a refused deleteAccount (wrong password) keeps the user signed in - a 403 is not a dead session", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 403, data: { detail: "Incorrect password." } })
    mount()
    await expect(ctx().deleteAccount("wrong")).rejects.toBeTruthy()
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
    expect(localStorage.getItem(STORAGE_KEY)).not.toBeNull()
  })

  it("logoutAll calls the server first, then signs out", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    mount()
    await act(() => ctx().logoutAll())
    expect(calls.map((c) => `${c.method} ${c.url} ${c.auth}`)).toEqual(["post /api/auth/logout-all Bearer tok-1"])
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
  })

  it("logoutAll failing keeps the session (nothing was revoked)", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 500 })
    mount()
    await expect(ctx().logoutAll()).rejects.toBeTruthy()
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
  })

  it("a 401 on an authenticated request signs the user out (revoked/expired token)", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 401, data: { detail: "Token is no longer valid" } })
    mount()
    await expect(api.get("/api/chats")).rejects.toBeTruthy()
    await waitFor(() => expect(screen.getByTestId("who")).toHaveTextContent("signed out"))
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it("a 401 on login (wrong password) does NOT trigger a sign-out of anything", async () => {
    respond = () => ({ status: 401, data: { detail: "Incorrect email or password." } })
    mount()
    await expect(api.post("/api/auth/login", {})).rejects.toBeTruthy() // no token was attached
    expect(screen.getByTestId("who")).toHaveTextContent("signed out")
  })

  it("non-401 errors leave the session alone", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 500 })
    mount()
    await expect(api.get("/api/chats")).rejects.toBeTruthy()
    expect(screen.getByTestId("who")).toHaveTextContent("Ada")
  })

  it("removes its response interceptor on unmount (no stacking across mounts)", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token: "tok-1", user: USER }))
    respond = () => ({ status: 401 })
    const { unmount } = mount()
    unmount()
    await expect(api.get("/api/chats")).rejects.toBeTruthy()
    expect(localStorage.getItem(STORAGE_KEY)).not.toBeNull() // the unmounted provider didn't react
  })
})

describe("apiErrorMessage", () => {
  const axiosError = (data: unknown) =>
    new AxiosError("x", "400", undefined, null, { data, status: 400, statusText: "", headers: {}, config: {} as InternalAxiosRequestConfig })

  it("prefers a string detail from the server", () => {
    expect(apiErrorMessage(axiosError({ detail: "Too many sign-in attempts. Please try again in 5 minutes." }), "fallback")).toBe(
      "Too many sign-in attempts. Please try again in 5 minutes.",
    )
  })
  it("falls back for validation-style (non-string) details and non-axios errors", () => {
    expect(apiErrorMessage(axiosError({ detail: [{ msg: "bad" }] }), "fallback")).toBe("fallback")
    expect(apiErrorMessage(axiosError(undefined), "fallback")).toBe("fallback")
    expect(apiErrorMessage(new Error("boom"), "fallback")).toBe("fallback")
  })
})
