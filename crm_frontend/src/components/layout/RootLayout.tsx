import { Outlet } from "react-router-dom"
import { Sidebar } from "./Sidebar"
import { Header } from "./Header"

/*
  Shell, per DESIGN.md section 6.
  Canvas is neutral #F7F7F7, sidebar 232px, topbar 52px.
*/
export function RootLayout() {
    return (
        <div className="min-h-screen bg-canvas font-sans text-ink">
            <Sidebar />
            <div className="ml-[232px] flex min-h-screen flex-col">
                <Header />
                <main className="w-full flex-1 bg-canvas">
                    <Outlet />
                </main>
            </div>
        </div>
    )
}
