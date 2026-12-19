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
