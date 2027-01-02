// src/lib/roles.ts
/**
 * The roles this product has, and the two sets a screen gates on.
 *
 * Three roles: admin, member, viewer. The API is the authority for what each one
 * may do - `app/core/permissions.py` in the backend - and these sets are the same
 * split written once for the screens:
 *
 *   WRITERS  what `require_member()` allows: admin and member. Every write.
 *   ADMINS   what `require_admin()` allows: admin alone. Users, billing,
 *            credentials, the audit log, and the board's own stages.
 *   EVERYONE what `require_viewer()` allows: any authenticated role. Reads.
 *
 * The bug this file exists to stop: guards written against "manager" and "staff",
 * roles that have never existed here. A guard that names a role nobody has is not
 * a restriction, it is a lockout - it hid Finance, Reports, Quotes, Inventory,
 * Campaigns, Templates and the audit trail from a member the API would have let
 * straight in, and it hid the "New contact" and "Create invoice" buttons from the
 * people whose job is to press them.
 */

export const ROLES = ['admin', 'member', 'viewer'] as const

export type Role = (typeof ROLES)[number]

/** Admin and member: the roles the API's write routes accept. */
export const WRITERS: Role[] = ['admin', 'member']

/** Admin alone: the API's administrative routes. */
export const ADMINS: Role[] = ['admin']

/** Any authenticated role: the API's read routes. */
export const EVERYONE: Role[] = ['admin', 'member', 'viewer']

/**
 * A role name as the API sent it, or null when it is one this app does not know.
 *
 * An older workspace can still hold a custom role name. The API keeps read access
 * for it (`require_viewer` accepts any role), so an unknown name is treated as a
 * reader rather than as nobody.
 */
export function knownRole(name: string | null | undefined): Role | null {
  if (!name) return null
  // Lowercased first: the API compares role names case-insensitively, so a
  // screen that compares them exactly disagrees with the server about who may
  // do what, and a name that arrives as "Admin" hid the screen from the
  // administrator it was meant for.
  const lowered = name.trim().toLowerCase()
  return (ROLES as readonly string[]).includes(lowered) ? (lowered as Role) : null
}

/** Whether a person with this role may see something that requires `roles`. */
export function roleAllows(name: string | null | undefined, roles: Role[]): boolean {
  const known = knownRole(name)
  return known ? roles.includes(known) : roles.includes('viewer')
}
