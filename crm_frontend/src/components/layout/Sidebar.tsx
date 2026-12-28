import { Eye, UserPlus, BarChart3, Upload, LayoutDashboard, Users, Network, DollarSign, Package, Inbox, Megaphone, LogOut, Handshake, Settings as SettingsIcon, MessageSquareText, History, CheckSquare, Building2, FileText, CopyCheck } from "lucide-react"
import { NavLink, useNavigate } from "react-router-dom"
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
import { RoleGuard } from "@/components/auth/RoleGuard"
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet"

/*
  Sidebar, per DESIGN.md section 6: 232px, panel-alt, hairline right.

  Below the lg breakpoint the rail would be 36% of a 640px screen, so the same
  rows move into a drawer that opens from the header instead of sitting on the
  page. One list of links, two placements: a narrow layout that quietly drops
  a link is worse than one that keeps it a tap away.
  Rows are 30px with a 6px radius. The active row is a sunken fill with ink
  text; there is no accent bar, no uppercase tracking, and avatars keep
  their colour.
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

function GroupLabel({ children }: { children: React.ReactNode }) {
  return <p className="px-2 pb-1.5 pt-4 text-micro font-medium text-ink-4">{children}</p>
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
    const inbox = useModuleEnabled('inbox');
    const deals = useModuleEnabled('deals');
    const leadsModule = useModuleEnabled('leads');
    const finance = useModuleEnabled('finance');
    const inventory = useModuleEnabled('inventory');
    const campaigns = useModuleEnabled('campaigns');
    const navigate = useNavigate();

    const handleLogout = async () => {
        // Awaited: the token has to be dead on the server before the screen
        // says the session ended.
        await logout();
        navigate('/login', { replace: true });
    };

    const displayName = user?.name || 'User';
    const displayRole = user?.role_name || 'Member';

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

                <nav aria-label="Main menu" className="flex flex-col gap-px">
                    <NavLink to="/" className={({ isActive }) => navRowClass(isActive)}>
                        <LayoutDashboard className="size-[15px] shrink-0 text-ink-3 group-[.bg-sunken]:text-ink" strokeWidth={1.5} />
                        <span>Dashboard</span>
                    </NavLink>
                    <NavLink to="/companies" className={({ isActive }) => navRowClass(isActive)}>
                        <Building2 className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Companies</span>
                    </NavLink>
                    <NavLink to="/contacts" className={({ isActive }) => navRowClass(isActive)}>
                        <Users className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Contacts</span>
                    </NavLink>
                    <NavLink to="/duplicates" className={({ isActive }) => navRowClass(isActive)}>
                        <CopyCheck className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Duplicates</span>
                    </NavLink>
                    <NavLink to="/mailboxes" className={({ isActive }) => navRowClass(isActive)}>
                        <Inbox className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Mailboxes</span>
                    </NavLink>
                    <NavLink to="/custom-fields" className={({ isActive }) => navRowClass(isActive)}>
                        <SettingsIcon className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Custom fields</span>
                    </NavLink>
                    <NavLink to="/price-book" className={({ isActive }) => navRowClass(isActive)}>
                        <DollarSign className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Price book</span>
                    </NavLink>
                    {leadsModule ? (
                        <NavLink to="/leads" className={({ isActive }) => navRowClass(isActive)}>
                            <UserPlus className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Leads</span>
                        </NavLink>
                    ) : null}
                    {deals ? (
                        <>
                            <NavLink to="/pipeline" className={({ isActive }) => navRowClass(isActive)}>
                                <Network className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Pipeline</span>
                            </NavLink>
                            <NavLink to="/deals" className={({ isActive }) => navRowClass(isActive)}>
                                <Handshake className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Deals</span>
                            </NavLink>
                        </>
                    ) : null}
                    {inbox ? (
                        <NavLink to="/inbox" className={({ isActive }) => navRowClass(isActive)}>
                            <Inbox className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Inbox</span>
                        </NavLink>
                    ) : null}
                    <NavLink to="/import" className={({ isActive }) => navRowClass(isActive)}>
                        <Upload className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Import</span>
                    </NavLink>
                    {/* Tasks are not a module: every workspace has them. */}
                    <NavLink to="/evidence" className={({ isActive }) => navRowClass(isActive)}>
                        <Eye className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Who's looking</span>
                    </NavLink>
                    <NavLink to="/tasks" className={({ isActive }) => navRowClass(isActive)}>
                        <CheckSquare className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Tasks</span>
                    </NavLink>
                </nav>

                <RoleGuard allowedRoles={['admin', 'manager']}>
                    <GroupLabel>Operations</GroupLabel>
                    <nav aria-label="Operations" className="flex flex-col gap-px">
                        {finance ? (
                            <NavLink to="/finance" className={({ isActive }) => navRowClass(isActive)}>
                                <DollarSign className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Finance</span>
                            </NavLink>
                        ) : null}
                        {finance ? (
                            <NavLink to="/reports" className={({ isActive }) => navRowClass(isActive)}>
                                <BarChart3 className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Reports</span>
                            </NavLink>
                        ) : null}
                        {finance ? (
                            <NavLink to="/quotes" className={({ isActive }) => navRowClass(isActive)}>
                                <FileText className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Quotes</span>
                            </NavLink>
                        ) : null}
                        {inventory ? (
                            <NavLink to="/inventory" className={({ isActive }) => navRowClass(isActive)}>
                                <Package className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Inventory</span>
                            </NavLink>
                        ) : null}
                        {campaigns ? (
                            <>
                                <NavLink to="/campaigns" className={({ isActive }) => navRowClass(isActive)}>
                                    <Megaphone className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                    <span>Campaigns</span>
                                </NavLink>
                                <NavLink to="/templates" className={({ isActive }) => navRowClass(isActive)}>
                                    <MessageSquareText className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                    <span>Templates</span>
                                </NavLink>
                            </>
                        ) : null}
                    </nav>
                </RoleGuard>

                <GroupLabel>Account</GroupLabel>
                <nav aria-label="Account" className="flex flex-col gap-px">
                    {/* Who changed what is the owner's evidence, so it sits with the
                        workspace's own records, not in operator tooling. */}
                    <RoleGuard allowedRoles={['admin', 'manager']}>
                        <NavLink to="/audit" className={({ isActive }) => navRowClass(isActive)}>
                            <History className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Audit trail</span>
                        </NavLink>
                    </RoleGuard>
                    <NavLink to="/settings" className={({ isActive }) => navRowClass(isActive)}>
                        <SettingsIcon className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Settings</span>
                    </NavLink>
                </nav>

                {/* Operator tooling: a utility row, not a peer of the product's own pages. */}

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

                <nav aria-label="Main menu" className="flex flex-col gap-px">
                    <NavLink to="/" className={({ isActive }) => navRowClass(isActive)}>
                        <LayoutDashboard className="size-[15px] shrink-0 text-ink-3 group-[.bg-sunken]:text-ink" strokeWidth={1.5} />
                        <span>Dashboard</span>
                    </NavLink>
                    <NavLink to="/companies" className={({ isActive }) => navRowClass(isActive)}>
                        <Building2 className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Companies</span>
                    </NavLink>
                    <NavLink to="/contacts" className={({ isActive }) => navRowClass(isActive)}>
                        <Users className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Contacts</span>
                    </NavLink>
                    {leadsModule ? (
                        <NavLink to="/leads" className={({ isActive }) => navRowClass(isActive)}>
                            <UserPlus className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Leads</span>
                        </NavLink>
                    ) : null}
                    {deals ? (
                        <>
                            <NavLink to="/pipeline" className={({ isActive }) => navRowClass(isActive)}>
                                <Network className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Pipeline</span>
                            </NavLink>
                            <NavLink to="/deals" className={({ isActive }) => navRowClass(isActive)}>
                                <Handshake className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Deals</span>
                            </NavLink>
                        </>
                    ) : null}
                    {inbox ? (
                        <NavLink to="/inbox" className={({ isActive }) => navRowClass(isActive)}>
                            <Inbox className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Inbox</span>
                        </NavLink>
                    ) : null}
                    <NavLink to="/import" className={({ isActive }) => navRowClass(isActive)}>
                        <Upload className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Import</span>
                    </NavLink>
                    {/* Tasks are not a module: every workspace has them. */}
                    <NavLink to="/evidence" className={({ isActive }) => navRowClass(isActive)}>
                        <Eye className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Who's looking</span>
                    </NavLink>
                    <NavLink to="/tasks" className={({ isActive }) => navRowClass(isActive)}>
                        <CheckSquare className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Tasks</span>
                    </NavLink>
                </nav>

                <RoleGuard allowedRoles={['admin', 'manager']}>
                    <GroupLabel>Operations</GroupLabel>
                    <nav aria-label="Operations" className="flex flex-col gap-px">
                        {finance ? (
                            <NavLink to="/finance" className={({ isActive }) => navRowClass(isActive)}>
                                <DollarSign className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Finance</span>
                            </NavLink>
                        ) : null}
                        {finance ? (
                            <NavLink to="/reports" className={({ isActive }) => navRowClass(isActive)}>
                                <BarChart3 className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Reports</span>
                            </NavLink>
                        ) : null}
                        {finance ? (
                            <NavLink to="/quotes" className={({ isActive }) => navRowClass(isActive)}>
                                <FileText className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Quotes</span>
                            </NavLink>
                        ) : null}
                        {inventory ? (
                            <NavLink to="/inventory" className={({ isActive }) => navRowClass(isActive)}>
                                <Package className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                <span>Inventory</span>
                            </NavLink>
                        ) : null}
                        {campaigns ? (
                            <>
                                <NavLink to="/campaigns" className={({ isActive }) => navRowClass(isActive)}>
                                    <Megaphone className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                    <span>Campaigns</span>
                                </NavLink>
                                <NavLink to="/templates" className={({ isActive }) => navRowClass(isActive)}>
                                    <MessageSquareText className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                                    <span>Templates</span>
                                </NavLink>
                            </>
                        ) : null}
                    </nav>
                </RoleGuard>

                <GroupLabel>Account</GroupLabel>
                <nav aria-label="Account" className="flex flex-col gap-px">
                    {/* Who changed what is the owner's evidence, so it sits with the
                        workspace's own records, not in operator tooling. */}
                    <RoleGuard allowedRoles={['admin', 'manager']}>
                        <NavLink to="/audit" className={({ isActive }) => navRowClass(isActive)}>
                            <History className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Audit trail</span>
                        </NavLink>
                    </RoleGuard>
                    <NavLink to="/settings" className={({ isActive }) => navRowClass(isActive)}>
                        <SettingsIcon className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                        <span>Settings</span>
                    </NavLink>
                </nav>

                {/* Operator tooling: a utility row, not a peer of the product's own pages. */}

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
        
                    </div>
                </SheetContent>
            </Sheet>
        </>
    )
}
