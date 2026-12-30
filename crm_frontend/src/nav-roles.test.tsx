// src/nav-roles.test.tsx
/**
 * The sidebar against the role matrix the API enforces.
 *
 * What this guards: a rep can reach the screens their role opens. The sidebar used
 * to wrap Finance, Reports, Quotes, Inventory, Campaigns, Templates and the audit
 * trail in `RoleGuard allowedRoles={['admin', 'manager']}`, and "manager" is not a
 * role this product has - the roles are admin, member and viewer. A guard naming a
 * role nobody holds is not a restriction, it is a lockout: a member saw none of
 * those screens while the API answered every one of them.
 *
 * The last test is the general one: no guard anywhere may name a role outside the
 * three, so the next guard written from memory fails here instead of in front of a
 * customer.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { AuthContext } from '@/contexts/auth-context'
import type { User } from '@/contexts/auth-context'
import { Sidebar } from '@/components/layout/Sidebar'

// Hoisted: a vi.mock factory runs before the module body, so the map it reads has
// to be created first.
const workspace = vi.hoisted(() => ({ modules: {} as Record<string, boolean> }))

vi.mock('@/hooks/useModules', () => ({
  useModuleEnabled: (name: string) => workspace.modules[name] ?? true,
}))

function person(role: string): User {
  return {
    id: 1,
    email: 'rep@example.com',
    name: 'Rep',
    tenant_id: 1,
    role_id: 2,
    role_name: role,
    role: { name: role },
    created_at: '2026-01-01T00:00:00Z',
    workspace_currency: 'INR',
  } as unknown as User
}

function renderSidebar(role: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const auth = {
    user: person(role),
    token: 'test-token',
    isAuthenticated: true,
    isLoading: false,
    login: async () => ({ mfaRequired: false }),
    loginWithSecondFactor: async () => {},
    register: async () => {},
    logout: async () => {},
    updateUser: () => {},
    refreshUser: async () => {},
  }
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={auth as never}>
        <MemoryRouter>
          <Sidebar />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

const link = (label: string) => screen.queryByRole('link', { name: label })

describe('the sidebar against the role matrix', () => {
  it('offers a member every operations screen the API lets them open', () => {
    renderSidebar('member')

    for (const label of ['Finance', 'Reports', 'Quotes', 'Inventory', 'Campaigns', 'Templates']) {
      expect(link(label), label).toBeTruthy()
    }
  })

  it('offers a viewer every operations screen, because every read is require_viewer', () => {
    renderSidebar('viewer')

    for (const label of ['Finance', 'Reports', 'Quotes', 'Inventory', 'Campaigns', 'Templates']) {
      expect(link(label), label).toBeTruthy()
    }
  })

  it('offers the audit trail to everyone now that the activity feed has a screen', () => {
    // The page carries two feeds: the log, which the API keeps to an admin, and
    // the activity feed, which any role may read. The row is the page, so every
    // role gets the row and the page hides the tab.
    renderSidebar('member')
    expect(screen.getAllByRole('link', { name: 'Audit trail' }).length).toBeGreaterThan(0)

    renderSidebar('viewer')
    expect(screen.getAllByRole('link', { name: 'Audit trail' }).length).toBeGreaterThan(0)
  })

  it('does not offer a screen from a module the workspace does not have', () => {
    workspace.modules.campaigns = false
    try {
      renderSidebar('member')
      expect(link('Campaigns')).toBeNull()
      expect(link('Templates')).toBeNull()
      expect(link('Finance')).toBeTruthy()
    } finally {
      delete workspace.modules.campaigns
    }
  })

  it('names only roles this product has, in every guard', () => {
    const files = import.meta.glob('/src/**/*.{ts,tsx}', {
      query: '?raw',
      import: 'default',
      eager: true,
    }) as Record<string, string>
    const real = new Set(['admin', 'member', 'viewer'])
    const offenders: string[] = []

    for (const [path, source] of Object.entries(files)) {
      for (const guard of source.matchAll(/allowedRoles=\{?\[([^\]]*)\]/g)) {
        for (const name of guard[1].matchAll(/'([^']+)'|"([^"]+)"/g)) {
          const role = name[1] ?? name[2]
          if (role && !real.has(role)) offenders.push(`${path}: ${role}`)
        }
      }
    }

    expect(offenders).toEqual([])
  })
})
