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

const dealsData = {
  items: [
        {
          id: 41,
          lead_id: null,
          contact_id: 3,
          contact_name: 'Anita Rao',
          lead_name: null,
          value_cents: 2500000,
          currency: 'INR',
          seller_id: null,
          tenant_id: 7,
          created_at: '2026-12-30T10:00:00+05:30',
          stage_id: 2,
          stage: { id: 2, name: 'Negotiation', position: 2, probability: 50, is_won: false, is_closed: false },
          probability: 50,
          expected_close_date: null,
          lost_reason: null,
        },
        {
          id: 42,
          lead_id: null,
          contact_id: 4,
          contact_name: 'Vikram Shah',
          lead_name: null,
          value_cents: 900000,
          currency: 'INR',
          seller_id: null,
          tenant_id: 7,
          created_at: '2026-12-28T10:00:00+05:30',
          stage_id: 3,
          probability: 100,
          expected_close_date: null,
          lost_reason: null,
        },
  ],
  total: 2,
}

const stageRows = [
  { id: 1, name: 'New', position: 1, probability: 10, is_won: false, is_closed: false },
  { id: 2, name: 'Negotiation', position: 2, probability: 50, is_won: false, is_closed: false },
  { id: 3, name: 'Won', position: 3, probability: 100, is_won: true, is_closed: true },
]

vi.mock('@/hooks/useDeals', () => ({
  useDeals: () => ({
    data: dealsData,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
}))

vi.mock('@/hooks/useDealStages', () => ({
  useDealStages: () => ({ data: stageRows }),
}))

const emptyList = { items: [], total: 0 }

vi.mock('@/hooks/useContacts', () => ({
  useContacts: () => ({ data: emptyList, isLoading: false, isError: false }),
}))

vi.mock('@/hooks/useLeads', () => ({
  useLeads: () => ({ data: emptyList, isLoading: false, isError: false }),
}))

vi.mock('@/components/finance/SalesTargetCard', () => ({
  SalesTargetCard: () => null,
}))

vi.mock('@/components/tasks/RecordTasks', () => ({
  RecordTasks: () => null,
}))

vi.mock('@/components/deals/DealNotesAndFiles', () => ({
  DealNotesAndFiles: () => null,
}))

vi.mock('@/components/tags/RecordTags', () => ({
  RecordTags: () => null,
}))

const mailboxRows = [
  {
    id: 9,
    address: 'orders@shop.example',
    status: 'ok',
    last_error: null,
    created_at: '2026-12-01T09:00:00+05:30',
  },
]

vi.mock('@/hooks/useMailboxes', () => ({
  useMailboxes: () => ({
    data: mailboxRows,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
  }),
  useStartSignIn: () => ({ mutate: () => {}, isPending: false }),
  useSyncMailbox: () => ({ mutate: () => {}, isPending: false }),
  useDisconnectMailbox: () => ({ mutate: () => {}, isPending: false }),
}))

const inboxConvos = [
  {
    id: 77,
    customer_number: '+919000000077',
    last_message_at: '2026-12-30T10:00:00+05:30',
    assigned_user_id: null,
    assigned_user_name: null,
    contact_id: 3,
    contact_name: 'Anita Rao',
  },
]

const inboxMessages = [
  {
    id: 501,
    direction: 'inbound',
    body: 'Do you have the tumbler in steel?',
    created_at: '2026-12-30T10:00:00+05:30',
    sentiment: null,
    media: [],
  },
]

vi.mock('@/hooks/useAssignment', () => ({
  useAssignedConversations: () => ({ data: inboxConvos, isLoading: false, isError: false, refetch: () => {} }),
  useAssignConversation: () => ({ mutate: () => {}, isPending: false }),
  useAssignees: () => ({ data: [] }),
}))

vi.mock('@/hooks/useMessages', () => ({
  useMessages: () => ({
    messages: inboxMessages,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => {},
    hasNextPage: false,
    fetchNextPage: () => {},
    isFetchingNextPage: false,
    whatsappState: 'on',
  }),
}))

vi.mock('@/hooks/useWhatsAppStatus', () => ({
  useWhatsAppStatus: () => ({ data: { configured: true }, isError: false }),
}))

vi.mock('@/hooks/useCommunications', () => ({
  useSendWhatsApp: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useSendInvoice', () => ({
  defaultCaption: () => '',
  useSendInvoice: () => ({ mutate: () => {}, isPending: false }),
  useThreadInvoices: () => ({ data: [] }),
}))

vi.mock('@/hooks/useSavedReplies', () => ({
  useSavedReplies: () => ({ data: [] }),
  useSaveReply: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useFollowupQueue', () => ({
  FOLLOWUP_LABELS: {},
  useDismissFollowup: () => ({ mutate: () => {}, isPending: false }),
  useFollowupQueue: () => ({ data: { lists: {} } }),
}))

vi.mock('@/hooks/useAISuggestions', () => ({
  useAISuggestions: () => ({ mutate: () => {}, isPending: false, reset: () => {} }),
}))

vi.mock('@/hooks/useAiSummary', () => ({
  useAiSummary: () => ({ mutate: () => {}, isPending: false }),
}))

vi.mock('@/hooks/useSentiment', () => ({
  useSentiment: () => ({ mutate: () => {}, isPending: false }),
}))

import { Tasks } from '@/pages/Tasks'
import { Inventory } from '@/pages/Inventory'
import { Campaigns } from '@/pages/Campaigns'
import CustomFields from '@/pages/CustomFields'
import Duplicates from '@/pages/Duplicates'
import Deals from '@/pages/Deals'
import Mailboxes from '@/pages/Mailboxes'
import { InboxPage } from '@/pages/InboxPage'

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

describe('the deals board', () => {
  // The board and the list are two renderings of the same deals and the controls
  // differ between them, so each case looks at both: the board for New deal and
  // the drag, the list for Delete.
  const toList = () => fireEvent.click(screen.getByText('List'))

  it('offers a member the controls that create and remove a deal', () => {
    auth.role = 'member'
    renderPage(<Deals />)
    expect(screen.queryByText(/New deal/i)).not.toBeNull()
    toList()
    // The table and the stacked list are both in the DOM, one hidden by CSS.
    expect(screen.queryAllByLabelText(/Delete deal 41/i).length).toBeGreaterThan(0)
  })

  it('offers a viewer none of it, and gives it the stage as a word', () => {
    auth.role = 'viewer'
    renderPage(<Deals />)
    expect(screen.queryByText(/New deal/i)).toBeNull()
    toList()
    expect(screen.queryAllByLabelText(/Delete deal 41/i).length).toBe(0)
    // The stage is a word, not a dropdown whose every pick would be refused.
    expect(screen.queryAllByText(/^Negotiation$/).length).toBeGreaterThan(0)
    expect(screen.queryAllByRole('combobox').length).toBe(0)
  })

  it('offers a member Reopen on a deal in a closed stage, and a viewer nothing', () => {
    // Reopen appears on the board card and in the list, so both are checked.
    auth.role = 'member'
    const member = renderPage(<Deals />)
    expect(screen.queryAllByText(/^Reopen$/).length).toBeGreaterThan(0)
    toList()
    expect(screen.queryAllByText(/^Reopen$/).length).toBeGreaterThan(0)
    member.unmount()

    auth.role = 'viewer'
    renderPage(<Deals />)
    expect(screen.queryAllByText(/^Reopen$/).length).toBe(0)
    toList()
    expect(screen.queryAllByText(/^Reopen$/).length).toBe(0)
  })

  it('does not let a viewer drag a card to another stage', () => {
    auth.role = 'member'
    const member = renderPage(<Deals />)
    const handlesForMember = member.container.querySelectorAll('[data-rfd-drag-handle-draggable-id]').length
    member.unmount()

    auth.role = 'viewer'
    const viewer = renderPage(<Deals />)
    const handlesForViewer = viewer.container.querySelectorAll('[data-rfd-drag-handle-draggable-id]').length

    expect(handlesForMember).toBeGreaterThan(0)
    expect(handlesForViewer).toBe(0)
  })
})

describe('the mailboxes screen', () => {
  it('offers a member the controls that connect and read a mailbox', () => {
    auth.role = 'member'
    renderPage(<Mailboxes />)
    expect(screen.queryByLabelText(/Connect an Outlook mailbox/i)).not.toBeNull()
    expect(screen.queryByLabelText(/Read orders@shop.example now/i)).not.toBeNull()
    expect(screen.queryByLabelText(/Disconnect orders@shop.example/i)).not.toBeNull()
  })

  it('offers a viewer none of them', () => {
    auth.role = 'viewer'
    renderPage(<Mailboxes />)
    expect(screen.queryByLabelText(/Connect an Outlook mailbox/i)).toBeNull()
    expect(screen.queryByLabelText(/Read orders@shop.example now/i)).toBeNull()
    expect(screen.queryByLabelText(/Disconnect orders@shop.example/i)).toBeNull()
  })
})

describe('a conversation in the inbox', () => {
  it('offers a member the controls that reply and the paid calls', () => {
    auth.role = 'member'
    renderPage(<InboxPage />)
    expect(screen.queryByLabelText(/^Send message$/)).not.toBeNull()
    expect(screen.queryByLabelText(/Send a template into this chat/i)).not.toBeNull()
    expect(screen.queryByText(/Suggest replies/i)).not.toBeNull()
    expect(screen.queryByText(/Summarise/i)).not.toBeNull()
    expect((screen.getByLabelText(/^Owner$/i) as HTMLSelectElement).disabled).toBe(false)
  })

  it('offers a viewer none of them, and says why the box is shut', () => {
    auth.role = 'viewer'
    renderPage(<InboxPage />)
    expect(screen.queryByLabelText(/^Send message$/)).toBeNull()
    expect(screen.queryByLabelText(/Send a template into this chat/i)).toBeNull()
    expect(screen.queryByText(/Suggest replies/i)).toBeNull()
    expect(screen.queryByText(/Summarise/i)).toBeNull()
    const box = screen.getByLabelText(/Reply to this contact/i) as HTMLInputElement
    expect(box.disabled).toBe(true)
    expect(box.placeholder).toMatch(/An admin or member can reply in this thread/i)
    // The thread can still be read and its owner seen; a viewer cannot move it.
    expect((screen.getByLabelText(/^Owner$/i) as HTMLSelectElement).disabled).toBe(true)
  })
})
