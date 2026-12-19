import { describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { refreshAfterSend } from './afterSend'

/**
 * What a send makes stale.
 *
 * The auditor's finding was that a successful retry, and a send that changes the
 * customer's WhatsApp state, were invisible without a reload: the thread kept
 * saying pending, and the pill kept saying "not on WhatsApp" on a number that had
 * just accepted a message. Both are the same defect - the client caused an event
 * and did not refetch what the event changed.
 */
function client() {
  const queryClient = new QueryClient()
  const spy = vi.spyOn(queryClient, 'invalidateQueries')
  return { queryClient, spy }
}

describe('after a send', () => {
  it('refetches the thread, the conversation list and the invoices', () => {
    const { queryClient, spy } = client()

    refreshAfterSend(queryClient, { conversationId: 7, toNumber: '+919444285541' })

    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey))
    expect(keys).toContain(JSON.stringify(['messages', 7]))
    expect(keys).toContain(JSON.stringify(['messages', '+919444285541']))
    expect(keys).toContain(JSON.stringify(['conversations']))
    // The invoices carry the customer's whatsapp_state, which is what the send
    // dialog warns from: without this the warning survives a send that proved it
    // wrong.
    expect(keys).toContain(JSON.stringify(['invoices']))
  })

  it('still refreshes the conversation list when there is no thread to name', () => {
    const { queryClient, spy } = client()

    refreshAfterSend(queryClient)

    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey))
    expect(keys).toEqual([JSON.stringify(['conversations']), JSON.stringify(['invoices'])])
  })
})
