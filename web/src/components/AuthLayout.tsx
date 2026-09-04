import type { ReactNode } from "react"

import { BrandLogo } from "./BrandLogo"

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div
      className="flex min-h-svh flex-col items-center justify-center gap-10 px-4 py-16"
      style={{
        backgroundColor: "#f0f9ff",
        backgroundImage:
          "linear-gradient(to bottom right, rgba(56,189,248,0.12), transparent 60%), " +
          "linear-gradient(to right, rgba(15,23,42,0.05) 1px, transparent 1px), " +
          "linear-gradient(to bottom, rgba(15,23,42,0.05) 1px, transparent 1px)",
        backgroundSize: "auto, 40px 40px, 40px 40px",
      }}
    >
      <BrandLogo withTagline />
      <div className="w-full max-w-md rounded-3xl bg-white/90 p-8 shadow-xl ring-1 ring-slate-200 backdrop-blur-sm">
        {children}
      </div>
    </div>
  )
}
