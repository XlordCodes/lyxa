// src/pipeline-stages.test.tsx
/**
 * The pipeline stages card.
 *
 * What this guards: the board is visible to everybody and changeable by an admin,
 * which is exactly what the stage routes answer - `GET /stages` for any role,
 * `POST`, `PATCH` and `DELETE` for an admin. A member used to have no screen for
 * the board at all; the fix must not hand them buttons that answer 403.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { AuthContext } from '@/contexts/auth-context'
import type { User } from '@/contexts/auth-context'
import { PipelineStagesCard } from '@/components/settings/PipelineStagesCard'

const stages = [
  { id: 1, name: 'New', position: 0, probability: 10, is_won: false, is_closed: false },
  { id: 2, name: 'Awaiting PO', position: 1, probability: 80, is_won: false, is_closed: false },
  { id: 3, name: 'Won', position: 2, probability: 100, is_won: true, is_closed: true },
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

function renderCard(role: string) {
  vi.spyOn(api, 'get').mockResolvedValue({ data: stages } as never)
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
        <PipelineStagesCard />
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

describe('the pipeline stages card', () => {
  it('shows the board to a member without the controls that would be refused', async () => {
    renderCard('member')

    expect(await screen.findByText('Awaiting PO')).toBeTruthy()
    expect(screen.getByText('New')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Add stage' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull()
  })

  it('lets an admin add and rename a stage, which is what the routes allow', async () => {
    renderCard('admin')

    expect(await screen.findByRole('button', { name: 'Add stage' })).toBeTruthy()
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Rename' }).length).toBe(3))
    expect(screen.getByLabelText('New stage name')).toBeTruthy()
  })
})
