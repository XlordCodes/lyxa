import { CommandSearch } from "./CommandSearch"
import { NotificationsBell } from "./NotificationsBell"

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
                {/* The bell that used to do nothing. It opens the list, and its
                    badge is the unread count the same request returns. */}
                <NotificationsBell />
            </div>
        </header>
    )
}
