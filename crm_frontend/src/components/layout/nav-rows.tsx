// src/components/layout/nav-rows.tsx
/**
 * The sidebar's rows, drawn. The list itself lives in `nav.ts`; this file only
 * renders it, because a module that exports both components and plain values
 * breaks fast refresh and the lint says so.
 */

import { NavLink } from 'react-router-dom'

import type { NavGroup } from '@/components/layout/nav'

export function GroupLabel({ children }: { children: React.ReactNode }) {
  return <p className="px-2 pb-1.5 pt-4 text-micro font-medium text-ink-4">{children}</p>
}

/** The groups, as rows. One renderer for the rail and for the drawer. */
export function NavRows({
  groups,
  rowClass,
}: {
  groups: NavGroup[]
  rowClass: (isActive: boolean) => string
}) {
  return (
    <>
      {groups.map((group) => (
        <div key={group.aria}>
          {group.label ? <GroupLabel>{group.label}</GroupLabel> : null}
          <nav aria-label={group.aria} className="flex flex-col gap-px">
            {group.rows.map((row) => {
              const Icon = row.icon
              return (
                <NavLink key={row.to} to={row.to} className={({ isActive }) => rowClass(isActive)}>
                  <Icon className="size-[15px] shrink-0 text-ink-3" strokeWidth={1.5} />
                  <span>{row.label}</span>
                </NavLink>
              )
            })}
          </nav>
        </div>
      ))}
    </>
  )
}
