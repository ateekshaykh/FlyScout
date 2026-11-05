import type { ReactNode } from "react"

import { BrandLogo } from "./BrandLogo"
import { ThemeToggle } from "./ThemeToggle"

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-10 px-4 py-16">
      <ThemeToggle className="fixed top-4 right-4 z-50" />

      <BrandLogo withTagline />
      <div className="w-full max-w-md glass-strong rounded-3xl p-8">{children}</div>
    </div>
  )
}
