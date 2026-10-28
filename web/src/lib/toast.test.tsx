import { act, render, renderHook, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ToastProvider } from "./toast"
import { useToast } from "./toast-context"

function Trigger({ message }: { message: string }) {
  const toast = useToast()
  return <button onClick={() => toast(message)}>show {message}</button>
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe("toasts", () => {
  it("shows a message as a status announcement", () => {
    render(
      <ToastProvider>
        <Trigger message="Profile updated" />
      </ToastProvider>,
    )
    act(() => screen.getByText("show Profile updated").click())
    expect(screen.getByRole("status")).toHaveTextContent("Profile updated")
  })

  it("dismisses itself after three seconds, not before", () => {
    render(
      <ToastProvider>
        <Trigger message="Saved" />
      </ToastProvider>,
    )
    act(() => screen.getByText("show Saved").click())
    act(() => vi.advanceTimersByTime(2999))
    expect(screen.getByRole("status")).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1))
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("stacks several, each expiring on its own clock", () => {
    render(
      <ToastProvider>
        <Trigger message="one" />
        <Trigger message="two" />
      </ToastProvider>,
    )
    act(() => screen.getByText("show one").click())
    act(() => vi.advanceTimersByTime(2000))
    act(() => screen.getByText("show two").click())
    expect(screen.getAllByRole("status")).toHaveLength(2)
    act(() => vi.advanceTimersByTime(1000)) // "one" is now 3s old, "two" 1s
    expect(screen.getAllByRole("status")).toHaveLength(1)
    expect(screen.getByRole("status")).toHaveTextContent("two")
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("useToast outside a provider fails loudly instead of silently dropping messages", () => {
    vi.spyOn(console, "error").mockImplementation(() => {})
    expect(() => renderHook(() => useToast())).toThrow("useToast() must be used within <ToastProvider>")
    vi.restoreAllMocks()
  })
})
