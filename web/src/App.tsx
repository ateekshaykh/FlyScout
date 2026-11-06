import { lazy, Suspense, useEffect } from "react"
import { BrowserRouter, Route, Routes } from "react-router-dom"
import { Loader2 } from "lucide-react"

import { ProtectedRoute } from "@/components/ProtectedRoute"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AuthProvider } from "@/lib/auth"
import { applyTheme, getStoredTheme } from "@/lib/theme"
import { ToastProvider } from "@/lib/toast"
import Landing from "@/pages/Landing"
import ForgotPassword from "@/pages/ForgotPassword"
import Login from "@/pages/Login"
import NotFound from "@/pages/NotFound"
import Register from "@/pages/Register"
import ResetPassword from "@/pages/ResetPassword"
import VerifyEmail from "@/pages/VerifyEmail"

// Lazy - this pulls in react-markdown/remark-gfm (the biggest chunk of the
// whole app, per the build's own size warning) purely for rendering the
// assistant's replies, which an anonymous visitor never needs just to see
// the landing page or sign up.
const Dashboard = lazy(() => import("@/pages/Dashboard"))

function PageLoadingFallback() {
  return (
    <div className="flex min-h-svh items-center justify-center bg-background">
      <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
    </div>
  )
}

export default function App() {
  // Applied once, here, rather than only inside Sidebar.tsx (dashboard-only)
  // - otherwise a saved dark-mode preference was silently ignored on every
  // page except the dashboard (Landing, Login, Register always rendered
  // light regardless of what the user last chose).
  useEffect(() => {
    applyTheme(getStoredTheme())
  }, [])

  return (
    <AuthProvider>
      <ToastProvider>
        <TooltipProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/" element={<Landing />} />
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Register />} />
              <Route path="/forgot-password" element={<ForgotPassword />} />
              <Route path="/reset-password" element={<ResetPassword />} />
              <Route path="/verify-email" element={<VerifyEmail />} />
              <Route path="/confirm-email-change" element={<VerifyEmail kind="change" />} />
              {/* :chatId is optional in effect - both routes render the same
                  Dashboard, which reads useParams().chatId (undefined on
                  the bare path) to know whether it's showing a specific
                  past chat or a blank "new chat" state. */}
              <Route
                path="/dashboard"
                element={
                  <ProtectedRoute>
                    <Suspense fallback={<PageLoadingFallback />}>
                      <Dashboard />
                    </Suspense>
                  </ProtectedRoute>
                }
              />
              <Route
                path="/dashboard/:chatId"
                element={
                  <ProtectedRoute>
                    <Suspense fallback={<PageLoadingFallback />}>
                      <Dashboard />
                    </Suspense>
                  </ProtectedRoute>
                }
              />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </BrowserRouter>
        </TooltipProvider>
      </ToastProvider>
    </AuthProvider>
  )
}
