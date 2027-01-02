// src/a-viewer-sees-no-write-control.test.tsx
/**
 * A viewer reads and changes nothing, so a viewer is offered nothing to change.
 *
 * The API is the authority - every write route requires a member - but a screen
 * that shows a viewer a Convert, a New product or a Cancel has told them the
 * product will do something it then refuses with a 403. These tests render the
 * same screen twice, as a viewer and as a member, and check that the control is
 * absent for one and present for the other. A guard that hid the control from
 * everybody would pass a viewer-only test and break the product, which is why
 * each case checks both.
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const auth = { role: 'member' as string }

vi.mock('@/hooks/useAuth', () => ({
  useAuth: () => ({ user: { id: 1, tenant_id: 7, role_name: auth.role, email: 'a@b.c' } }),
}))

vi.mock('@/hooks/useTasks', () => ({
  useTasks: () => ({
    data: [
      {
        id: 11,
        title: 'Call the new lead',
        status: 'open',
        due_at: null,
        contact_id: null,
        lead_id: null,
        deal_id: null,
        conversation_id: null,
      },
    ],
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useCloseTask: () => ({ mutate: () => {}, isPending: false }),
  useUpdateTask: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useProducts', () => ({
  useProducts: () => ({
    data: {
      items: [{ id: 3, name: 'Steel tumbler', sku: 'ST-1', price: '250.00', stock: 4, reorder_point: 2 }],
      total: 1,
    },
    isLoading: false,
    isError: false,
    error: null,
    refetch: () => {},
  }),
}))

vi.mock('@/hooks/useCreateProduct', () => ({
  useCreateProduct: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useAdjustStock', () => ({
  useAdjustStock: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useWorkspaceCurrency', () => ({
  useWorkspaceCurrency: () => 'INR',
}))

import { Tasks } from '@/pages/Tasks'
import { Inventory } from '@/pages/Inventory'

function renderPage(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  auth.role = 'member'
})

describe('the tasks screen', () => {
  it('offers a member the controls that change a task', () => {
    auth.role = 'member'
    renderPage(<Tasks />)
    expect(screen.queryByLabelText(/Mark done: Call the new lead/i)).not.toBeNull()
  })

  it('offers a viewer none of them', () => {
    auth.role = 'viewer'
    renderPage(<Tasks />)
    expect(screen.queryByLabelText(/Mark done: Call the new lead/i)).toBeNull()
    expect(screen.queryByText(/^Cancel$/)).toBeNull()
  })
})

describe('the inventory screen', () => {
  it('offers a member the control that adds a product', () => {
    auth.role = 'member'
    renderPage(<Inventory />)
    expect(screen.queryByText(/New Product/i)).not.toBeNull()
  })

  it('offers a viewer none of it', () => {
    auth.role = 'viewer'
    renderPage(<Inventory />)
    expect(screen.queryByText(/New Product/i)).toBeNull()
    expect(screen.queryByLabelText(/Adjust stock for Steel tumbler/i)).toBeNull()
  })
})
