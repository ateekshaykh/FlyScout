import { createContext, useContext } from "react"

export const ToastContext = createContext<((message: string) => void) | null>(null)

export function useToast(): (message: string) => void {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error("useToast() must be used within <ToastProvider>")
  return ctx
}
