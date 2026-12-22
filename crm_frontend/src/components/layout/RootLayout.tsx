import { useEffect, useState } from "react"
import { Outlet, useLocation } from "react-router-dom"
import { Sidebar } from "./Sidebar"
import { Header } from "./Header"
import { ErrorBoundary } from "@/components/ui/error-boundary"
import { AskPanel } from "@/components/ai/AskPanel"
import { VerifyEmailBanner } from "./VerifyEmailBanner"

/*
  Shell, per DESIGN.md section 6.
  Canvas is neutral #F7F7F7, sidebar 232px, topbar 52px.
*/
export function RootLayout() {
    // The boundary is keyed to the path, so walking to another screen clears a
    // screen that failed instead of leaving the error standing over the new one.
    const { pathname } = useLocation()
    // Below lg the navigation is a drawer; a link inside it changes the path,
    // and the drawer closing is the page arriving rather than a second tap.
    const [navOpen, setNavOpen] = useState(false)
    useEffect(() => setNavOpen(false), [pathname])
    return (
        <div className="min-h-screen bg-canvas font-sans text-ink">
            {/* First thing in the tab order, and invisible until it has focus:
                the sidebar is ten links deep, so without this a keyboard user
                tabs through the whole navigation to reach the page they asked
                for. */}
            <a
                href="#main"
                className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-sm focus:bg-panel focus:px-3 focus:py-2 focus:text-label focus:text-ink"
            >
                Skip to main content
            </a>
            <Sidebar open={navOpen} onClose={() => setNavOpen(false)} />
            <div className="flex min-h-screen flex-col lg:ml-[232px]">
                <Header onOpenNav={() => setNavOpen(true)} />
                <VerifyEmailBanner />
                <main id="main" tabIndex={-1} className="w-full flex-1 bg-canvas outline-none">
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
