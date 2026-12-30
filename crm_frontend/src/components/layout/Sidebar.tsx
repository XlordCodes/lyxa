import { LogOut, Settings as SettingsIcon } from "lucide-react"
import { useNavigate } from "react-router-dom"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useModuleEnabled } from "@/hooks/useModules"
import { useAuth } from "@/hooks/useAuth"
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet"
import { navGroupsFor, type NavModule } from "@/components/layout/nav"
import { NavRows } from "@/components/layout/nav-rows"

/*
  Sidebar, per DESIGN.md section 6: 232px, panel-alt, hairline right.

  Below the lg breakpoint the rail would be 36% of a 640px screen, so the same
  rows move into a drawer that opens from the header instead of sitting on the
  page. One list of links, two placements: a narrow layout that quietly drops
  a link is worse than one that keeps it a tap away.
  Rows are 30px with a 6px radius. The active row is a sunken fill with ink
  text; there is no accent bar, no uppercase tracking, and avatars keep
  their colour.

  What a row is gated on lives with the row, in `nav.ts`, because it is the
  same question in both placements and because the answer comes from the API
  rather than from a guess made here.
*/

const rowBase =
  "group flex h-[30px] items-center gap-2.5 rounded-sm px-2 text-body transition-colors duration-1 ease-standard"

function navRowClass(isActive: boolean) {
  return `${rowBase} ${
    isActive
      ? "bg-sunken text-ink font-medium"
      : "text-ink-2 hover:bg-sunken/70 hover:text-ink"
  }`
}

function initials(name: string) {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("")
}

export function Sidebar({
    open = false,
    onClose,
}: {
    open?: boolean
    onClose?: () => void
} = {}) {
    const { user, logout } = useAuth();
    // A module the workspace does not have is not in the sidebar at all: a
    // disabled row would be an invitation to a 404.
    const modules: Record<NavModule, boolean> = {
        inbox: useModuleEnabled('inbox'),
        deals: useModuleEnabled('deals'),
        leads: useModuleEnabled('leads'),
        finance: useModuleEnabled('finance'),
        inventory: useModuleEnabled('inventory'),
        campaigns: useModuleEnabled('campaigns'),
    };
    const navigate = useNavigate();

    const groups = navGroupsFor(user?.role_name, (module) => modules[module]);

    const handleLogout = async () => {
        // Awaited: the token has to be dead on the server before the screen
        // says the session ended.
        await logout();
        navigate('/login', { replace: true });
    };

    const displayName = user?.name || 'User';
    const displayRole = user?.role_name || 'Member';

    const accountMenu = (
        <div className="mt-auto pt-3">
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button className="flex w-full items-center gap-2.5 rounded-sm p-2 text-left transition-colors duration-1 ease-standard hover:bg-sunken/70 focus-visible:bg-sunken/70">
                        <span
                            aria-hidden
                            className="flex size-[26px] shrink-0 items-center justify-center rounded-full border border-line bg-sunken text-[10px] font-semibold tracking-[0.02em] text-ink-2"
                        >
                            {initials(displayName)}
                        </span>
                        <span className="min-w-0 flex-1">
                            <span className="block truncate text-label font-medium text-ink">{displayName}</span>
                            {/*
                              The role, and nothing about the service. The
                              dot that used to sit here was app health: it
                              told every tenant user whether our machinery
                              was up, from a probe that could not fail.
                            */}
                            <span className="text-micro font-normal capitalize text-ink-3">
                                {displayRole}
                            </span>
                        </span>
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent className="w-56 rounded-md border-line shadow-e2" align="start" side="right" sideOffset={8}>
                    <DropdownMenuLabel className="px-2 py-1.5 text-micro font-medium text-ink-3">My account</DropdownMenuLabel>
                    <DropdownMenuSeparator className="bg-line" />
                    <DropdownMenuGroup>
                        <DropdownMenuItem
                            onClick={() => navigate('/settings')}
                            className="mx-1 cursor-pointer rounded-sm text-label text-ink focus:bg-sunken"
                        >
                            <SettingsIcon className="mr-2 size-3.5 text-ink-3" strokeWidth={1.5} />
                            Settings
                        </DropdownMenuItem>
                    </DropdownMenuGroup>
                    <DropdownMenuSeparator className="bg-line" />
                    <DropdownMenuItem
                        onClick={handleLogout}
                        className="mx-1 cursor-pointer rounded-sm text-label font-medium text-risk focus:bg-risk-quiet focus:text-risk"
                    >
                        <LogOut className="size-3.5" strokeWidth={1.5} />
                        Log out
                    </DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
        </div>
    )

    return (
                <>
            {/* Desktop keeps the fixed rail DESIGN.md section 6 asks for. Below
                lg the same rows live in a drawer instead: at 640px a 232px rail
                leaves 408px of page, which is where the Settings tabs went to
                three rows and every table lost its columns. */}
            <aside className="fixed left-0 top-0 z-50 hidden h-full w-[232px] flex-col border-r border-line bg-panel-alt px-2.5 pb-3 pt-3.5 lg:flex">

                <div className="flex items-baseline gap-1.5 px-2 pb-4 pt-0.5">
                    <span className="text-title font-semibold tracking-[-0.015em] text-ink">Lyxa</span>
                    <span className="text-micro font-medium text-ink-4">CRM</span>
                </div>

                <NavRows groups={groups} rowClass={navRowClass} />

                {accountMenu}

            </aside>

            {/* The drawer. Same rows, same order, so nothing is only on the wide
                layout. It closes itself on a navigation (RootLayout watches the
                path) and on Escape, which the dialog underneath already does. */}
            <Sheet open={open} onOpenChange={(next) => { if (!next) onClose?.() }}>
                <SheetContent
                    side="left"
                    className="w-[232px] max-w-[85vw] gap-0 border-r border-line bg-panel-alt p-0 lg:hidden"
                >
                    <SheetTitle className="sr-only">Menu</SheetTitle>
                    <div className="flex h-full flex-col px-2.5 pb-3 pt-3.5">

                <div className="flex items-baseline gap-1.5 px-2 pb-4 pt-0.5">
                    <span className="text-title font-semibold tracking-[-0.015em] text-ink">Lyxa</span>
                    <span className="text-micro font-medium text-ink-4">CRM</span>
                </div>

                <NavRows groups={groups} rowClass={navRowClass} />

                {accountMenu}

                    </div>
                </SheetContent>
            </Sheet>
                </>
    )
}
