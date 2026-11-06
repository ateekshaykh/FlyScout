import axios from "axios"

// http://127.0.0.1:8000 in dev (see .env.development); override with
// VITE_API_BASE_URL for a deployed backend. `||` (not `??`) deliberately -
// an unset build arg bakes in as an empty string, not undefined/null, so
// `??` alone wouldn't fall back to the default (see web/Dockerfile).
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"

export const api = axios.create({
  baseURL: API_BASE_URL,
})

export interface AuthUser {
  id: string
  name: string
  email: string
  // Absent on sessions stored before verification existed - read as "not verified".
  email_verified?: boolean
}

export interface AuthResponse {
  access_token: string
  token_type: string
  user: AuthUser
}

export async function registerUser(name: string, email: string, password: string): Promise<AuthResponse> {
  const { data } = await api.post<AuthResponse>("/api/auth/register", { name, email, password })
  return data
}

export async function loginUser(email: string, password: string): Promise<AuthResponse> {
  const { data } = await api.post<AuthResponse>("/api/auth/login", { email, password })
  return data
}

export async function getMe(): Promise<AuthUser> {
  const { data } = await api.get<AuthUser>("/api/auth/me")
  return data
}

/** Redeems the token from the verification email. Needs no sign-in. */
export async function verifyEmail(token: string): Promise<AuthUser> {
  const { data } = await api.post<AuthUser>("/api/auth/verify-email", { token })
  return data
}

/** Asks for a reset link. The answer is the same whether or not the address has an account. */
export async function requestPasswordReset(email: string): Promise<void> {
  await api.post("/api/auth/forgot-password", { email })
}

export async function resetPassword(token: string, password: string): Promise<void> {
  await api.post("/api/auth/reset-password", { token, password })
}

/** Starts an email change: the link goes to the NEW address. The answer is the same whether or not it's taken. */
export async function requestEmailChange(newEmail: string, password: string): Promise<void> {
  await api.post("/api/auth/change-email", { new_email: newEmail, password })
}

/** Redeems the link sent to the new address. Needs no sign-in. */
export async function confirmEmailChange(token: string): Promise<AuthUser> {
  const { data } = await api.post<AuthUser>("/api/auth/confirm-email-change", { token })
  return data
}

/** Changes the password. Every other session ends; the reply carries this device's fresh token. */
export async function changePasswordRequest(currentPassword: string, newPassword: string): Promise<AuthResponse> {
  const { data } = await api.post<AuthResponse>("/api/auth/change-password", {
    current_password: currentPassword,
    new_password: newPassword,
  })
  return data
}

/** Permanently deletes the signed-in account. Fails with 403 on a wrong password. */
export async function deleteAccountWithPassword(password: string): Promise<void> {
  await api.post("/api/auth/delete-account", { password })
}

export async function resendVerificationEmail(): Promise<void> {
  await api.post("/api/auth/resend-verification")
}

export async function updateProfileName(name: string): Promise<AuthResponse> {
  const { data } = await api.patch<AuthResponse>("/api/auth/me", { name })
  return data
}

// Short-lived, single-use credential for the chat WebSocket - the JWT itself
// never goes in the WS URL (see backend/auth.py).
export async function getWsTicket(): Promise<string> {
  const { data } = await api.post<{ ticket: string }>("/api/auth/ws-ticket")
  return data.ticket
}

// Ends THIS sign-in on the server (its token stops working immediately), so a
// token someone copied out of storage is dead too. Other devices stay signed in.
// The token is passed explicitly: the caller clears the default header right after.
export async function logoutThisDevice(token: string): Promise<void> {
  await api.post("/api/auth/logout", null, { headers: { Authorization: `Bearer ${token}` } })
}

// Revokes every token issued to this user, on all devices (including this one).
export async function logoutAllDevices(): Promise<void> {
  await api.post("/api/auth/logout-all")
}

export interface ChatSummary {
  id: string
  title: string
  updated_at: string
}

// Shaped to match the backend's chat_messages rows (and ChatPanel's own
// ChatItem union) directly - kind selects which of the other fields is set.
export interface StoredChatMessage {
  kind: "user" | "assistant" | "flights" | "outbound_options" | "reseller_options" | "notice"
  text: string | null
  payload: {
    outbound: unknown
    flights: unknown
    options: unknown
    index: unknown
    currency: unknown
    sellers: unknown
  } | null
  tone: "system" | "error" | null
}

export async function listChats(): Promise<ChatSummary[]> {
  const { data } = await api.get<ChatSummary[]>("/api/chats")
  return data
}

export async function getChatMessages(chatId: string): Promise<StoredChatMessage[]> {
  const { data } = await api.get<StoredChatMessage[]>(`/api/chats/${chatId}/messages`)
  return data
}

export async function deleteChat(chatId: string): Promise<void> {
  await api.delete(`/api/chats/${chatId}`)
}

// Durable travel preferences - unlike chats above, these are meant to be
// read back and applied to every future search (see backend/preferences.py).
export interface UserPreferences {
  max_stops: number | null
  preferred_cabin: string | null
  preferred_airlines: string[]
  avoided_airlines: string[]
  max_price: number | null
  notes: string | null
}

export async function getPreferences(): Promise<UserPreferences> {
  const { data } = await api.get<UserPreferences>("/api/preferences")
  return data
}

/** PUT, not PATCH - always send the complete object; an omitted/blank
 * field genuinely clears that preference (unlike the agent's own
 * save_preference tool, which only ever merges in what it's told). */
export async function updatePreferences(preferences: UserPreferences): Promise<UserPreferences> {
  const { data } = await api.put<UserPreferences>("/api/preferences", preferences)
  return data
}

/** Extracts a human-readable message from a failed axios request to our API. */
export function apiErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err)) {
    const detail = (err.response?.data as { detail?: string } | undefined)?.detail
    if (typeof detail === "string") return detail
  }
  return fallback
}
