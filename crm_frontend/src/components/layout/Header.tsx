import { Bell } from "lucide-react"
import { CommandSearch } from "./CommandSearch"

/*
  Topbar, per DESIGN.md section 6: 52px, panel fill, hairline bottom.
  The command field is the only thing that needs attention here.
*/
export function Header() {
    return (
        <header className="sticky top-0 z-40 flex h-[52px] w-full items-center justify-between border-b border-line bg-panel px-[18px]">
            <div className="flex max-w-[372px] flex-1 items-center">
                <CommandSearch />
            </div>
            <div className="flex items-center gap-1">
                <button
                    type="button"
                    aria-label="Notifications"
                    className="flex size-7 items-center justify-center rounded-sm text-ink-2 transition-colors duration-1 ease-standard hover:bg-sunken hover:text-ink"
                >
                    <Bell className="size-4" strokeWidth={1.5} />
                </button>
            </div>
        </header>
    )
}
