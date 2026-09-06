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

export async function updateProfileName(name: string): Promise<AuthResponse> {
  const { data } = await api.patch<AuthResponse>("/api/auth/me", { name })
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
