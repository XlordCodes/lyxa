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
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const auth = { role: 'member' as string }

const sampleCampaign = {
  id: 21,
  name: 'Restock notice',
  status: 'completed',
  channel: 'whatsapp',
  template_name: null,
  language_code: null,
  created_at: '2026-12-30T10:00:00+05:30',
  counts: { sent: 40, skipped: 2 },
}

const campaignRows: Record<string, unknown>[] = [sampleCampaign]

const campaignDetail = {
  id: 21,
  name: 'Restock notice',
  channel: 'whatsapp',
  template_name: '',
  language_code: 'en',
  status: 'completed',
  scheduled_at: null,
  created_at: '2026-12-30T10:00:00+05:30',
  completed_at: '2026-12-30T10:05:00+05:30',
  counts: { sent: 40, held: 3 },
  personalisation: [],
  segment: null,
  recipients: 43,
  reasons: [],
  delivered: [],
  delivered_total: 0,
  not_sent: [],
  not_sent_total: 0,
}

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

vi.mock('@/hooks/useCampaigns', () => ({
  campaignErrorMessage: () => 'the campaign was not sent',
  useCampaigns: () => ({
    data: campaignRows,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useSegments: () => ({ data: [] }),
  useSegmentFields: () => ({ data: [] }),
  useCreateCampaign: () => ({ mutate: () => {}, isPending: false, error: null }),
  useCreateSegment: () => ({ mutate: () => {}, isPending: false, error: null }),
  usePreviewSegment: () => ({ mutate: () => {}, isPending: false, error: null }),
  useCampaignDetail: () => ({ data: campaignDetail }),
  useResendHeld: () => ({ mutate: () => {}, isPending: false, isError: false, error: null }),
}))

vi.mock('@/hooks/useWhatsAppTemplates', () => ({
  useWhatsAppTemplates: () => ({ data: [] }),
}))

vi.mock('@/hooks/useSendAllowance', () => ({
  useSendAllowance: () => ({ data: undefined }),
}))

vi.mock('@/hooks/useCustomFields', () => ({
  useFieldDefinitions: () => ({
    data: [
      {
        id: 5,
        key: 'budget',
        label: 'Budget',
        field_type: 'number',
        options: null,
        required: false,
      },
    ],
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useCreateField: () => ({ mutate: () => {}, isPending: false }),
  useDeleteField: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useDuplicates', () => ({
  useDuplicateContacts: () => ({
    data: [
      {
        keep: { id: 31, name: 'Anita Rao', phone: '+919000000001', email: null, domain: null },
        other: { id: 32, name: 'Anita R', phone: '9000000001', email: null, domain: null },
        reasons: ['The same number, written two ways.'],
      },
    ],
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useDuplicateCompanies: () => ({
    data: [],
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useMergeRecords: () => ({ mutate: () => {}, isPending: false }),
}))

import { Tasks } from '@/pages/Tasks'
import { Inventory } from '@/pages/Inventory'
import { Campaigns } from '@/pages/Campaigns'
import CustomFields from '@/pages/CustomFields'
import Duplicates from '@/pages/Duplicates'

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
  campaignRows.length = 0
  campaignRows.push(sampleCampaign)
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

describe('the campaigns screen', () => {
  it('offers a member the control that starts a campaign', () => {
    auth.role = 'member'
    renderPage(<Campaigns />)
    expect(screen.queryByText(/New campaign/i)).not.toBeNull()
  })

  it('offers a viewer none of it', () => {
    auth.role = 'viewer'
    renderPage(<Campaigns />)
    expect(screen.queryByText(/New campaign/i)).toBeNull()
    expect(screen.queryByText(/Build your first campaign/i)).toBeNull()
  })
})

describe('the campaigns screen with none yet', () => {
  it('offers a member the button in the empty state', () => {
    campaignRows.length = 0
    auth.role = 'member'
    renderPage(<Campaigns />)
    expect(screen.queryByText(/Build your first campaign/i)).not.toBeNull()
  })

  it('offers a viewer none of it', () => {
    campaignRows.length = 0
    auth.role = 'viewer'
    renderPage(<Campaigns />)
    expect(screen.queryByText(/Build your first campaign/i)).toBeNull()
  })
})

describe('the custom fields screen', () => {
  it('offers a member the controls that add and remove a field', () => {
    auth.role = 'member'
    renderPage(<CustomFields />)
    expect(screen.queryByLabelText(/Add the field/i)).not.toBeNull()
    expect(screen.queryByLabelText(/Remove the Budget field/i)).not.toBeNull()
  })

  it('offers a viewer none of them', () => {
    auth.role = 'viewer'
    renderPage(<CustomFields />)
    expect(screen.queryByLabelText(/Add the field/i)).toBeNull()
    expect(screen.queryByLabelText(/Remove the Budget field/i)).toBeNull()
  })
})

describe('the duplicates screen', () => {
  it('offers a member the control that merges a pair', () => {
    auth.role = 'member'
    renderPage(<Duplicates />)
    expect(screen.queryByLabelText(/Keep Anita Rao and merge Anita R into it/i)).not.toBeNull()
  })

  it('offers a viewer none of it', () => {
    auth.role = 'viewer'
    renderPage(<Duplicates />)
    expect(screen.queryByLabelText(/Keep Anita Rao and merge Anita R into it/i)).toBeNull()
    expect(screen.queryByText(/^Keep this one$/)).toBeNull()
  })
})

describe('a campaign that had messages held back', () => {
  const open = () => {
    renderPage(<Campaigns />)
    fireEvent.click(screen.getByText('Restock notice'))
  }

  it('offers a member the control that sends them again', () => {
    auth.role = 'member'
    open()
    expect(screen.queryByText(/^Send them again$/)).not.toBeNull()
  })

  it('offers a viewer none of it, and says who can', () => {
    auth.role = 'viewer'
    open()
    expect(screen.queryByText(/^Send them again$/)).toBeNull()
    expect(screen.queryByText(/An admin or member can send them again/i)).not.toBeNull()
  })
})
