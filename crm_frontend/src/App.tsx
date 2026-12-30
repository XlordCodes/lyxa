import { BrowserRouter, Routes, Route } from "react-router-dom"
import { RootLayout } from "./components/layout/RootLayout"
import { ProtectedRoute } from "./components/layout/ProtectedRoute"
import { AuthProvider } from "./contexts/AuthContext"
import { QueryProvider } from "./providers/QueryProvider"
import Login from "./pages/Login"
import ForgotPassword from "./pages/ForgotPassword"
import Legal from "./pages/Legal"
import ResetPassword from "./pages/ResetPassword"
import AcceptInvite from "./pages/AcceptInvite"
import Register from "./pages/Register"
import Dashboard from "./pages/Dashboard"
import Reports from "./pages/Reports"
import { Evidence } from "./pages/Evidence"
import ImportPage from "./pages/Import"
import VerifyEmail from "./pages/VerifyEmail"
import Deals from "./pages/Deals"
import Pipeline from "./pages/Pipeline"
import { Contacts } from "./pages/Contacts"
import CustomFields from "./pages/CustomFields"
import PriceBook from "./pages/PriceBook"
import Duplicates from "./pages/Duplicates"
import Mailboxes from "./pages/Mailboxes"
import { Leads } from "./pages/Leads"
import PrintInvoice from "@/pages/PrintInvoice";
import { Finance } from "./pages/Finance"
import { Inventory } from "./pages/Inventory"
import { InboxPage } from "./pages/InboxPage"
import { Tasks } from "./pages/Tasks"
import { Companies } from "./pages/Companies"
import { Quotes } from "./pages/Quotes"
import { Campaigns } from "./pages/Campaigns"
import { Templates } from "./pages/Templates"
import Settings from "./pages/Settings"
import NotFound from "./pages/NotFound"
import { Audit } from "./pages/Audit"

import { ModuleRoute } from "@/components/layout/ModuleRoute"
import { RoleRoute } from "@/components/auth/RoleRoute"
import { SessionExpiredGate } from "@/components/auth/SessionExpiredGate"
import { ConfirmPasswordDialog } from "@/components/auth/ConfirmPasswordDialog"
import { Toaster } from "@/components/ui/sonner"
import { ADMINS } from '@/lib/roles';
import { PlatformConsole } from '@/pages/PlatformConsole'
import { PlatformSupport } from '@/pages/PlatformSupport';

function App() {
  return (
    <QueryProvider>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Login />} />
            {/* Public by nature: somebody who cannot sign in has no session to
                protect, and both pages are rate limited at the API. */}
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />
            <Route path="/verify-email" element={<VerifyEmail />} />
            <Route path="/accept-invite" element={<AcceptInvite />} />
            <Route path="/register" element={<Register />} />
            <Route path="/terms" element={<Legal document="terms" />} />
            <Route path="/privacy" element={<Legal document="privacy" />} />

            <Route element={<ProtectedRoute />}>
              {/* The print view is the document itself, so it sits outside the
                  shell: a printed invoice with a sidebar on it is not a
                  document a buyer can file. */}
              <Route path="/finance/invoices/:invoiceId/print" element={<PrintInvoice />} />
              <Route path="/" element={<RootLayout />}>
                <Route index element={<Dashboard />} />
                <Route path="pipeline" element={<ModuleRoute module="deals"><Pipeline /></ModuleRoute>} />
                <Route path="deals" element={<ModuleRoute module="deals"><Deals /></ModuleRoute>} />
                <Route path="contacts" element={<Contacts />} />
                <Route path="duplicates" element={<Duplicates />} />
                <Route path="custom-fields" element={<CustomFields />} />
                <Route path="price-book" element={<PriceBook />} />
                <Route path="mailboxes" element={<Mailboxes />} />
                <Route path="leads" element={<ModuleRoute module="leads"><Leads /></ModuleRoute>} />
                <Route path="finance" element={<ModuleRoute module="finance"><Finance /></ModuleRoute>} />
                <Route path="reports" element={<ModuleRoute module="finance"><Reports /></ModuleRoute>} />
                {/* Not module-gated: what a customer looked at is evidence about
                    a person, and every workspace with leads can use it. */}
                <Route path="evidence" element={<Evidence />} />
                <Route path="import" element={<ImportPage />} />
                <Route path="inventory" element={<ModuleRoute module="inventory"><Inventory /></ModuleRoute>} />
                <Route path="inbox" element={<ModuleRoute module="inbox"><InboxPage /></ModuleRoute>} />
                {/* Tasks hang off records in every module, so the page is not
                    module-gated: a workspace with only contacts still needs to be
                    reminded to call somebody. */}
                <Route path="tasks" element={<Tasks />} />
                {/* Companies hang off contacts in every module, so the list is
                    not module-gated either. */}
                <Route path="companies" element={<Companies />} />
                {/* A quote becomes an invoice, so the page sits behind the
                    finance module rather than in every workspace. */}
                <Route path="quotes" element={<ModuleRoute module="finance"><Quotes /></ModuleRoute>} />
                <Route path="campaigns" element={<ModuleRoute module="campaigns"><Campaigns /></ModuleRoute>} />
                <Route path="templates" element={<ModuleRoute module="campaigns"><Templates /></ModuleRoute>} />
                <Route path="settings" element={<Settings />} />
                <Route path="audit" element={<RoleRoute allowedRoles={ADMINS}><Audit /></RoleRoute>} />
                {/* The console is its own page behind the same login. Who may see
                    it is the server's answer: the route refuses anyone without the
                    console flag, and the page shows that refusal as it is. */}
                <Route path="platform" element={<PlatformConsole />} />
                <Route path="platform/businesses/:id" element={<PlatformSupport />} />
                {/* An unknown address inside the shell, so a typo lands on a
                    page that says so instead of a blank white screen. */}
                <Route path="*" element={<NotFound />} />
              </Route>
            </Route>
          </Routes>
          {/* Sits over the routes so a renewed session leaves the page intact. */}
          <SessionExpiredGate />
          {/* One password prompt for every destructive action, mounted once. */}
          <ConfirmPasswordDialog />
        </BrowserRouter>
        <Toaster position="top-right" />
      </AuthProvider>
    </QueryProvider>
  )
}

export default App
