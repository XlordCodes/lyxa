import { LayoutDashboard, Users, Network, DollarSign, Package, Inbox, Megaphone, Activity, LogOut, Handshake, Settings as SettingsIcon, MessageSquareText, History } from "lucide-react"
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
import { useHealth } from "@/hooks/useHealth"
import { useModuleEnabled } from "@/hooks/useModules"
import { SystemQueuesSheet } from "@/components/layout/SystemQueuesSheet"
import { useAuth } from "@/contexts/AuthContext"
import { RoleGuard } from "@/components/auth/RoleGuard"

/*
  Sidebar, per DESIGN.md section 6: 232px, panel-alt, hairline right.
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

export function Sidebar() {
    const { data: healthStatus = 'up' } = useHealth();
    const { user, logout } = useAuth();
    // A module the workspace does not have is not in the sidebar at all: a
    // disabled row would be an invitation to a 404.
    const inbox = useModuleEnabled('inbox');
    const deals = useModuleEnabled('deals');
    const finance = useModuleEnabled('finance');
    const inventory = useModuleEnabled('inventory');
    const campaigns = useModuleEnabled('campaigns');
    const navigate = useNavigate();

    const handleLogout = () => {
        logout();
        navigate('/login', { replace: true });
    };

    const displayName = user?.name || 'User';
    const displayRole = user?.role_name || 'Member';
    const healthy = healthStatus === 'up';

    return (
        <aside className="fixed left-0 top-0 z-50 flex h-full w-[232px] flex-col border-r border-line bg-panel-alt px-2.5 pb-3 pt-3.5">
            <div className="flex items-baseline gap-1.5 px-2 pb-4 pt-0.5">
                <span className="text-title font-semibold tracking-[-0.015em] text-ink">Northstar</span>
                <span className="text-micro font-medium text-ink-4">CRM</span>
            </div>

            <nav className="flex flex-col gap-px">
                <NavLink to="/" className={({ isActive }) => navRowClass(isActive)}>
                    <LayoutDashboard className="size-[15px] shrink-0 text-ink-3 group-[.bg-sunken]:text-ink" strokeWidth={1.5} />
                    <span>Dashboard</span>
                </NavLink>
                <NavLink to="/contacts" className={({ isActive }) => navRowClass(isActive)}>
                    <Users className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                    <span>Contacts</span>
                </NavLink>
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
            </nav>

            <RoleGuard allowedRoles={['admin', 'manager']}>
                <GroupLabel>Operations</GroupLabel>
                <nav className="flex flex-col gap-px">
                    {finance ? (
                        <NavLink to="/finance" className={({ isActive }) => navRowClass(isActive)}>
                            <DollarSign className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                            <span>Finance</span>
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
            <nav className="flex flex-col gap-px">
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
            <RoleGuard allowedRoles={['admin']}>
                <div className="mt-3 border-t border-line pt-2">
                    <SystemQueuesSheet>
                        <button className="flex w-full items-center gap-2 rounded-sm px-2 py-1 text-micro text-ink-3 transition-colors duration-1 ease-standard hover:bg-sunken/70 hover:text-ink-2">
                            <Activity className="size-3.5 shrink-0 text-ink-4" strokeWidth={1.5} />
                            <span>System queues</span>
                        </button>
                    </SystemQueuesSheet>
                </div>
            </RoleGuard>

            <div className="mt-auto pt-3">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <button className="flex w-full items-center gap-2.5 rounded-sm p-2 text-left outline-none transition-colors duration-1 ease-standard hover:bg-sunken/70 focus-visible:bg-sunken/70">
                            <span
                                aria-hidden
                                className="flex size-[26px] shrink-0 items-center justify-center rounded-full border border-line bg-sunken text-[10px] font-semibold tracking-[0.02em] text-ink-2"
                            >
                                {initials(displayName)}
                            </span>
                            <span className="min-w-0 flex-1">
                                <span className="block truncate text-label font-medium text-ink">{displayName}</span>
                                <span className="flex items-center gap-1.5 text-micro font-normal text-ink-3">
                                    <span
                                        aria-hidden
                                        className={`size-1.5 rounded-full ${healthy ? 'bg-positive' : 'bg-risk'}`}
                                    />
                                    <span className="capitalize">{displayRole}</span>
                                    <span aria-hidden className="text-ink-4">·</span>
                                    {healthy ? 'All systems up' : 'Degraded'}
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
    )
}
