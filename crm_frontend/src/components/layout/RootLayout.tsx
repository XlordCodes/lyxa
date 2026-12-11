import { Outlet, useLocation } from "react-router-dom"
import { Sidebar } from "./Sidebar"
import { Header } from "./Header"
import { ErrorBoundary } from "@/components/ui/error-boundary"
import { AskPanel } from "@/components/ai/AskPanel"

/*
  Shell, per DESIGN.md section 6.
  Canvas is neutral #F7F7F7, sidebar 232px, topbar 52px.
*/
export function RootLayout() {
    // The boundary is keyed to the path, so walking to another screen clears a
    // screen that failed instead of leaving the error standing over the new one.
    const { pathname } = useLocation()
    return (
        <div className="min-h-screen bg-canvas font-sans text-ink">
            <Sidebar />
            <div className="ml-[232px] flex min-h-screen flex-col">
                <Header />
                <main className="w-full flex-1 bg-canvas">
                    <ErrorBoundary variant="route" resetKey={pathname}>
                        <Outlet />
                    </ErrorBoundary>
                </main>
            </div>
            {/* The assistant is reachable from every page: Ctrl/Cmd + J, or a
                record screen handing over what it is showing. */}
            <AskPanel />
        </div>
    )
}
