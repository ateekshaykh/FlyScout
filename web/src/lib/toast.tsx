import { createContext, useCallback, useContext, useState } from "react"
import type { ReactNode } from "react"

interface ToastItem {
  id: string
  message: string
}

const ToastContext = createContext<((message: string) => void) | null>(null)

let nextId = 0
const DURATION_MS = 3000

/** Wrap the app once (see App.tsx) - components then just call useToast()
 * rather than reaching for a heavier library for the one thing this app
 * actually needs: a brief "it worked" confirmation (e.g. EditProfileDialog
 * closing silently on save gave no feedback that anything happened). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])

  const showToast = useCallback((message: string) => {
    const id = `${Date.now()}-${nextId++}`
    setToasts((prev) => [...prev, { id, message }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, DURATION_MS)
  }, [])

  return (
    <ToastContext.Provider value={showToast}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-6 z-[100] flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className="animate-in fade-in slide-in-from-bottom-2 pointer-events-auto rounded-full border border-border bg-card px-4 py-2 text-sm text-foreground shadow-lg duration-200"
          >
            {t.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): (message: string) => void {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error("useToast() must be used within <ToastProvider>")
  return ctx
}
