// src/components/layout/nav.ts
/**
 * The sidebar's rows, written once.
 *
 * The rail and the narrow-screen drawer are the same menu in two placements, so
 * they are one list rendered twice. They used to be two hand-written copies, which
 * meant every new screen had to be added twice and the two drifted whenever one
 * was missed.
 *
 * Each row carries the roles the API lets read that screen, and the module it
 * belongs to when it has one. Nothing here invents a restriction: a row's roles
 * come from the route behind it, and every read route in the product answers
 * `require_viewer`, so every row is open to any role; the audit trail's log tab
 * is the one thing an admin keeps to themselves, and the page hides it.
 */

import type { LucideIcon } from 'lucide-react'
import {
  BarChart3,
  Building2,
  CheckSquare,
  CopyCheck,
  DollarSign,
  Eye,
  FileText,
  Handshake,
  History,
  Inbox,
  LayoutDashboard,
  Megaphone,
  MessageSquareText,
  Network,
  Package,
  Settings as SettingsIcon,
  Upload,
  UserPlus,
  Users,
} from 'lucide-react'
import { EVERYONE, roleAllows, type Role } from '@/lib/roles'

/** A module a row belongs to. A workspace without it does not get the row. */
export type NavModule = 'inbox' | 'deals' | 'leads' | 'finance' | 'inventory' | 'campaigns'

export interface NavRow {
  to: string
  label: string
  icon: LucideIcon
  /** The roles the API lets read this screen. */
  roles: Role[]
  module?: NavModule
}

export interface NavGroup {
  /** The heading above the group, when it has one. */
  label?: string
  aria: string
  rows: NavRow[]
}

export const NAV_GROUPS: NavGroup[] = [
  {
    aria: 'Main menu',
    rows: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, roles: EVERYONE },
      { to: '/companies', label: 'Companies', icon: Building2, roles: EVERYONE },
      { to: '/contacts', label: 'Contacts', icon: Users, roles: EVERYONE },
      { to: '/duplicates', label: 'Duplicates', icon: CopyCheck, roles: EVERYONE },
      { to: '/mailboxes', label: 'Mailboxes', icon: Inbox, roles: EVERYONE },
      { to: '/custom-fields', label: 'Custom fields', icon: SettingsIcon, roles: EVERYONE },
      { to: '/price-book', label: 'Price book', icon: DollarSign, roles: EVERYONE },
      { to: '/leads', label: 'Leads', icon: UserPlus, roles: EVERYONE, module: 'leads' },
      { to: '/pipeline', label: 'Pipeline', icon: Network, roles: EVERYONE, module: 'deals' },
      { to: '/deals', label: 'Deals', icon: Handshake, roles: EVERYONE, module: 'deals' },
      { to: '/inbox', label: 'Inbox', icon: Inbox, roles: EVERYONE, module: 'inbox' },
      { to: '/import', label: 'Import', icon: Upload, roles: EVERYONE },
      // Tasks are not a module: every workspace has them.
      { to: '/evidence', label: "Who's looking", icon: Eye, roles: EVERYONE },
      { to: '/tasks', label: 'Tasks', icon: CheckSquare, roles: EVERYONE },
    ],
  },
  {
    label: 'Operations',
    aria: 'Operations',
    rows: [
      { to: '/finance', label: 'Finance', icon: DollarSign, roles: EVERYONE, module: 'finance' },
      // Reads on the report routes are require_member, unlike every other read.
      { to: '/reports', label: 'Reports', icon: BarChart3, roles: EVERYONE, module: 'finance' },
      { to: '/quotes', label: 'Quotes', icon: FileText, roles: EVERYONE, module: 'finance' },
      { to: '/inventory', label: 'Inventory', icon: Package, roles: EVERYONE, module: 'inventory' },
      { to: '/campaigns', label: 'Campaigns', icon: Megaphone, roles: EVERYONE, module: 'campaigns' },
      { to: '/templates', label: 'Templates', icon: MessageSquareText, roles: EVERYONE, module: 'campaigns' },
    ],
  },
  {
    label: 'Account',
    aria: 'Account',
    rows: [
      // The page carries two feeds: the log, which is require_admin, and the
      // activity feed, which is require_viewer. Everybody reaches the page; the
      // log tab is the admin's.
      { to: '/audit', label: 'Audit trail', icon: History, roles: EVERYONE },
      { to: '/settings', label: 'Settings', icon: SettingsIcon, roles: EVERYONE },
    ],
  },
]

/**
 * The groups one person should see: their role's rows, in a workspace that has
 * the modules those rows need.
 */
export function navGroupsFor(
  role: string | null | undefined,
  moduleOn: (module: NavModule) => boolean,
): NavGroup[] {
  return NAV_GROUPS.map((group) => ({
    ...group,
    rows: group.rows.filter(
      (row) => roleAllows(role, row.roles) && (!row.module || moduleOn(row.module)),
    ),
  })).filter((group) => group.rows.length > 0)
}

