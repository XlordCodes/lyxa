import { Menu } from "lucide-react"
import { CommandSearch } from "./CommandSearch"
import { NotificationsBell } from "./NotificationsBell"

/*
  Topbar, per DESIGN.md section 6: 52px, panel fill, hairline bottom.
  The command field is the only thing that needs attention here.
*/
export function Header({ onOpenNav }: { onOpenNav?: () => void } = {}) {
    return (
        <header className="sticky top-0 z-40 flex h-[52px] w-full items-center justify-between border-b border-line bg-panel px-[18px]">
            <div className="flex min-w-0 max-w-[372px] flex-1 items-center gap-1">
                {/* Only where the rail is not on the page: a menu button beside a
                    visible menu is a second way to do what is already done. */}
                {onOpenNav ? (
                    <button
                        type="button"
                        onClick={onOpenNav}
                        aria-label="Open the menu"
                        className="-ml-1 flex size-9 shrink-0 items-center justify-center rounded-sm text-ink-2 transition-colors duration-1 ease-standard hover:bg-sunken/70 hover:text-ink lg:hidden"
                    >
                        <Menu className="size-[18px]" strokeWidth={1.5} />
                    </button>
                ) : null}
                <CommandSearch />
            </div>
            <div className="flex items-center gap-1">
                {/* The bell that used to do nothing. It opens the list, and its
                    badge is the unread count the same request returns. */}
                <NotificationsBell />
            </div>
        </header>
    )
}
