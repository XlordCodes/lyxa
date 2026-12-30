// src/audit-activity.test.tsx
/**
 * The audit page's two feeds.
 *
 * What this guards: the activity feed has a screen, and the page shows exactly
 * what the routes answer. `GET /audit/logs` is `require_admin` and
 * `GET /audit/activity` is `require_viewer`, so an admin reads both tabs and
 * everybody else reads the activity one. Before this the page only knew how to
 * show the log, so the whole trail was admin-only and the feed nobody had built
 * was invisible to the people it is about.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { AuthContext } from '@/contexts/auth-context'
import type { User } from '@/contexts/auth-context'
import { Audit } from '@/pages/Audit'

const feed = [
  {
    id: 1,
    message: 'Forwarded email from Priya about the Diwali order',
    category: 'email',
    created_at: '2026-12-29T10:00:00Z',
    user_id: 1,
    user: { id: 1, email: 'rep@example.com' },
  },
]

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

function renderPage(role: string) {
  vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
    if (url === '/audit/activity') return { data: feed } as never
    if (url === '/audit/logs') return { data: [] } as never
    return { data: [] } as never
  })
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
          <Audit />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

describe('the audit page', () => {
  it('gives a member the activity feed and keeps the log to an admin', async () => {
    renderPage('member')

    expect(screen.getByRole('tab', { name: 'Activity' })).toBeTruthy()
    expect(screen.queryByRole('tab', { name: 'Changes' })).toBeNull()
    expect(
      await screen.findByText('Forwarded email from Priya about the Diwali order'),
    ).toBeTruthy()
  })

  it('gives an admin both feeds', () => {
    renderPage('admin')

    expect(screen.getByRole('tab', { name: 'Changes' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Activity' })).toBeTruthy()
  })
})
