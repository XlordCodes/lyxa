import type { QueryClient } from '@tanstack/react-query'

/**
 * What a send makes stale.
 *
 * A send is an event the client caused, so this is one refetch per affected
 * query, not a poll. Three things change when a message is accepted:
 *
 * - the thread it landed in (the row, and the customer's WhatsApp state, which
 *   the header pill and the composer placeholder read from the conversation);
 * - the conversation list, which shows the last message;
 * - the invoices, because each one carries its customer's whatsapp_state so the
 *   send dialog can warn before the button. Without this the warning stayed up
 *   on a number that had just accepted a message, which is the warning being
 *   wrong about now.
 *
 * A send that fails changes nothing and calls nothing: the server records
 * nothing on a failure that is not a 131026, and a 131026 makes the invoice
 * stale too, so the caller passes `sent: false` only when nothing was accepted.
 */
export function refreshAfterSend(
  queryClient: QueryClient,
  { conversationId, toNumber }: { conversationId?: number | null; toNumber?: string | null } = {},
): void {
  if (conversationId != null) {
    queryClient.invalidateQueries({ queryKey: ['messages', conversationId] })
  }
  if (toNumber) {
    queryClient.invalidateQueries({ queryKey: ['messages', toNumber] })
  }
  queryClient.invalidateQueries({ queryKey: ['conversations'] })
  queryClient.invalidateQueries({ queryKey: ['invoices'] })
}

/**
 * What a refused send makes stale: less than a successful one, but not nothing.
 *
 * A failure that changes nothing should refetch nothing, which is why this is
 * not refreshAfterSend. But a 131026 does change the record - the server writes
 * whatsapp_state not_on on the customer - so a screen that refetches nothing
 * keeps showing "on WhatsApp" for a number the database has already given up on.
 * The person then sees the pill flip at the same moment the toast tells them why,
 * which is two halves of one fact instead of one fact and one contradiction.
 *
 * Only the conversation's state and the contact record: not the thread, which has
 * no new message in it, and not the invoice list, which the failure did not touch.
 */
export function refreshAfterRefusedSend(
  queryClient: QueryClient,
  { conversationId, toNumber }: { conversationId?: number | null; toNumber?: string | null } = {},
): void {
  if (conversationId != null) {
    queryClient.invalidateQueries({ queryKey: ['messages', conversationId] })
  }
  if (toNumber) {
    queryClient.invalidateQueries({ queryKey: ['messages', toNumber] })
  }
  queryClient.invalidateQueries({ queryKey: ['contacts'] })
}
