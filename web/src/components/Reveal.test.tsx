import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

type Entry = { target: Element; isIntersecting: boolean; boundingClientRect: { top: number; left: number } }

class FakeIntersectionObserver {
  static current: FakeIntersectionObserver | null = null
  observed = new Set<Element>()
  callback: (entries: Entry[]) => void
  constructor(callback: (entries: Entry[]) => void) {
    this.callback = callback
    FakeIntersectionObserver.current = this
  }
  observe(el: Element) {
    this.observed.add(el)
  }
  unobserve(el: Element) {
    this.observed.delete(el)
  }
  disconnect() {}
  /** Simulate a batch of elements crossing into (or out of) view in one callback. */
  fire(entries: Array<{ el: Element; visible?: boolean; top?: number; left?: number }>) {
    this.callback(
      entries.map(({ el, visible = true, top = 0, left = 0 }) => ({ target: el, isIntersecting: visible, boundingClientRect: { top, left } })),
    )
  }
}

// Reveal keeps one module-level observer, so load a fresh copy of the module per test.
async function load() {
  vi.resetModules()
  vi.stubGlobal("IntersectionObserver", FakeIntersectionObserver)
  return (await import("./Reveal")).Reveal
}

beforeEach(() => {
  FakeIntersectionObserver.current = null
})

describe("Reveal", () => {
  it("renders its content hidden until it scrolls into view", async () => {
    const Reveal = await load()
    render(<Reveal>hello</Reveal>)
    const el = screen.getByText("hello")
    expect(el).toHaveClass("reveal")
    expect(el).not.toHaveAttribute("data-in-view")
    expect(FakeIntersectionObserver.current!.observed.has(el)).toBe(true)
  })

  it("reveals when intersecting, then stops observing (plays once)", async () => {
    const Reveal = await load()
    render(<Reveal>hello</Reveal>)
    const el = screen.getByText("hello")
    const io = FakeIntersectionObserver.current!

    io.fire([{ el, visible: false }])
    expect(el).not.toHaveAttribute("data-in-view") // not on screen yet

    io.fire([{ el }])
    expect(el).toHaveAttribute("data-in-view", "true")
    expect(io.observed.has(el)).toBe(false)
  })

  it("staggers elements that enter together, top to bottom then left to right", async () => {
    const Reveal = await load()
    render(
      <>
        <Reveal>third</Reveal>
        <Reveal>first</Reveal>
        <Reveal>second</Reveal>
      </>,
    )
    const [third, first, second] = ["third", "first", "second"].map((t) => screen.getByText(t))
    FakeIntersectionObserver.current!.fire([
      { el: third, top: 200 },
      { el: first, top: 100, left: 0 },
      { el: second, top: 100, left: 50 },
    ])
    expect(first.style.getPropertyValue("--reveal-delay")).toBe("0ms")
    expect(second.style.getPropertyValue("--reveal-delay")).toBe("120ms")
    expect(third.style.getPropertyValue("--reveal-delay")).toBe("240ms")
  })

  it("elements revealed in separate batches don't inherit each other's delay", async () => {
    const Reveal = await load()
    render(
      <>
        <Reveal>a</Reveal>
        <Reveal>b</Reveal>
      </>,
    )
    const [a, b] = [screen.getByText("a"), screen.getByText("b")]
    FakeIntersectionObserver.current!.fire([{ el: a }])
    FakeIntersectionObserver.current!.fire([{ el: b }]) // scrolled to later: plays immediately
    expect(a.style.getPropertyValue("--reveal-delay")).toBe("0ms")
    expect(b.style.getPropertyValue("--reveal-delay")).toBe("0ms")
  })

  it("a custom step sets the stagger", async () => {
    const Reveal = await load()
    render(
      <>
        <Reveal step={400}>x</Reveal>
        <Reveal step={400}>y</Reveal>
      </>,
    )
    const [x, y] = [screen.getByText("x"), screen.getByText("y")]
    FakeIntersectionObserver.current!.fire([
      { el: x, top: 1 },
      { el: y, top: 2 },
    ])
    expect(y.style.getPropertyValue("--reveal-delay")).toBe("400ms")
  })

  it("stops observing when unmounted", async () => {
    const Reveal = await load()
    const { unmount } = render(<Reveal>bye</Reveal>)
    const io = FakeIntersectionObserver.current!
    expect(io.observed.size).toBe(1)
    unmount()
    expect(io.observed.size).toBe(0)
  })

  it("without IntersectionObserver support, content is never left hidden", async () => {
    vi.resetModules()
    vi.stubGlobal("IntersectionObserver", undefined)
    const { Reveal } = await import("./Reveal")
    render(<Reveal>visible anyway</Reveal>)
    expect(screen.getByText("visible anyway")).toHaveAttribute("data-in-view", "true")
  })
})
