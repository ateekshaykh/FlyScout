import { act, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ChatMockup } from "./ChatMockup"

const USER_TEXT = "Round trip BOM to DEL, next Fri to Sun"

let intersect: () => void

function stubObserver() {
  let callback: IntersectionObserverCallback | null = null
  class FakeObserver {
    constructor(cb: IntersectionObserverCallback) {
      callback = cb
    }
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("IntersectionObserver", FakeObserver)
  intersect = () =>
    act(() => {
      callback?.([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver)
    })
}

function stubReducedMotion(reduced: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: reduced && query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {} }))
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

/** The input bar's text (the placeholder or what's been typed so far). */
function inputBarText() {
  return document.querySelector(".mock-caret")!.parentElement!.textContent
}

/** Text of the live conversation (the visible copy, not the invisible height-reserving one). */
function liveText() {
  const grid = document.querySelector(".grid")!
  return grid.lastElementChild!.textContent ?? ""
}

beforeEach(() => {
  vi.useFakeTimers()
  stubObserver()
  stubReducedMotion(false)
})

afterEach(() => {
  vi.useRealTimers()
})

describe("ChatMockup", () => {
  it("waits for the window to scroll into view before doing anything", async () => {
    render(<ChatMockup />)
    await advance(10_000)
    expect(liveText()).toBe("")
    expect(inputBarText()).toBe("Ask FlyScout anything")
  })

  it("keeps a blinking caret in the input bar from the very start", () => {
    render(<ChatMockup />)
    expect(document.querySelector(".mock-caret")).toBeInTheDocument()
  })

  it("types the message into the input character by character, then sends it", async () => {
    render(<ChatMockup />)
    intersect()
    await advance(500 + 26 * 6) // opening pause + a few keystrokes
    const partial = inputBarText()!
    expect(partial.length).toBeGreaterThan(0)
    expect(partial.length).toBeLessThan(USER_TEXT.length)
    expect(USER_TEXT.startsWith(partial)).toBe(true)
    expect(liveText()).toBe("") // not sent yet

    await advance(2000) // finish typing and send
    expect(inputBarText()).toBe("Ask FlyScout anything") // input cleared
    expect(liveText()).toContain(USER_TEXT) // ...and it's now a message
  })

  it("shows the typing dots, then streams the reply word by word", async () => {
    render(<ChatMockup />)
    intersect()
    await advance(500 + 38 * 40 + 350 + 450 + 100) // typed, sent, and into the first 'thinking' pause
    expect(document.querySelectorAll(".grid > div:last-child .animate-bounce")).toHaveLength(3)

    await advance(1000 + 42 * 3) // dots gone, a few words in
    expect(document.querySelectorAll(".grid > div:last-child .animate-bounce")).toHaveLength(0)
    const reply = liveText()
    expect(reply).toContain("Here's your outbound")
    expect(reply).not.toContain("price the return against it") // still streaming
  })

  it("plays the whole script: reply, outbound card, second reply, return card with badges", async () => {
    render(<ChatMockup />)
    intersect()
    await advance(15_000)
    const text = liveText()
    for (const expected of [
      USER_TEXT,
      "Here's your outbound - pick one and I'll price the return against it:",
      "6E 204",
      "06:15",
      "Return options, priced for your full round trip:",
      "6E 611",
      "₹9,850",
      "Cheapest",
      "Fastest",
      "Select",
    ]) {
      expect(text).toContain(expected)
    }
    expect(document.querySelector(".ring-primary\\/40")).toBeInTheDocument() // Select nudged at the end
    expect(document.querySelectorAll(".animate-bounce")).toHaveLength(0)
  })

  it("plays only once", async () => {
    render(<ChatMockup />)
    intersect()
    await advance(15_000)
    const finished = liveText()
    intersect() // scrolling past it again must not restart anything
    await advance(15_000)
    expect(liveText()).toBe(finished)
  })

  it("reserves the finished height up front with an invisible copy, so nothing jumps", () => {
    render(<ChatMockup />)
    const reserve = document.querySelector(".grid > .invisible")!
    expect(reserve.textContent).toContain("₹9,850") // the end state, present before it plays
    expect(reserve.textContent).toContain(USER_TEXT)
  })

  it("exposes the exchange to screen readers once, not letter by letter", async () => {
    render(<ChatMockup />)
    const summary = screen.getByText(/Example conversation\./)
    expect(summary).toHaveClass("sr-only")
    expect(summary.textContent).toContain(USER_TEXT)
    expect(document.querySelector("[aria-hidden='true'] .grid")).toBeInTheDocument() // the animated copy is hidden from them
  })

  it("stops its timers when unmounted mid-script", async () => {
    const { unmount } = render(<ChatMockup />)
    intersect()
    await advance(1000)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe("ChatMockup with reduced motion", () => {
  it("shows the finished conversation immediately, with no animation script or caret", async () => {
    stubReducedMotion(true)
    render(<ChatMockup />)
    expect(liveText()).toContain("₹9,850")
    expect(liveText()).toContain(USER_TEXT)
    expect(document.querySelector(".mock-caret")).not.toBeInTheDocument()
    expect(document.querySelector(".grid > .invisible")).not.toBeInTheDocument() // nothing to reserve space for
    expect(vi.getTimerCount()).toBe(0)
  })
})
