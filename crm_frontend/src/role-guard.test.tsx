// src/role-guard.test.tsx
/**
 * A guard that compares role names the way the API does.
 *
 * What this guards: RoleGuard used `allowedRoles.includes(user.role_name)`, a
 * case-sensitive comparison. The API sends the seeded lowercase names today, so
 * it works by luck; a name that arrives as "Admin" hid the screen from the
 * administrator it was meant for, and a role this build does not know was treated
 * as nobody rather than as the reader the API would accept.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

const state = { role: 'admin' as string | null | undefined }

vi.mock('@/hooks/useAuth', () => ({
  useAuth: () => ({ user: state.role === undefined ? null : { role_name: state.role } }),
}))

import { RoleGuard } from '@/components/auth/RoleGuard'

function renderGuard(allowed: string[]) {
  return render(
    <RoleGuard allowedRoles={allowed}>
      <p>the controls</p>
    </RoleGuard>,
  )
}

describe('the role guard', () => {
  it('shows a writer what a writer may do', () => {
    state.role = 'member'
    renderGuard(['admin', 'member'])
    expect(screen.queryByText('the controls')).not.toBeNull()
  })

  it('reads a role name whatever case it arrives in', () => {
    state.role = 'Admin'
    renderGuard(['admin'])
    expect(screen.queryByText('the controls')).not.toBeNull()
  })

  it('hides a writer control from a viewer', () => {
    state.role = 'viewer'
    renderGuard(['admin', 'member'])
    expect(screen.queryByText('the controls')).toBeNull()
  })

  it('treats a role this build does not know as a reader', () => {
    state.role = 'manager'
    renderGuard(['admin', 'member'])
    expect(screen.queryByText('the controls')).toBeNull()
  })

  it('shows a reader what a reader may see', () => {
    state.role = 'manager'
    renderGuard(['admin', 'member', 'viewer'])
    expect(screen.queryByText('the controls')).not.toBeNull()
  })
})
