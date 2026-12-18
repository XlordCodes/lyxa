import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

interface ReassignData {
  invoice_id: number
  contact_id: number
}

/**
 * Move an invoice to another customer in the workspace.
 *
 * This exists because the customer delete refuses with "Void or reassign them
 * before deleting the customer", and until there was a control that could
 * reassign, that sentence pointed at something nobody could do from the screen.
 * The money does not move: the total, the payments and the ledger entries stay
 * with the invoice, and the server writes a row in the trail saying whose it
 * was and whose it now is.
 */
export function useReassignInvoice() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: ReassignData) => {
      const response = await api.patch(`/finance/invoices/${data.invoice_id}/customer`, {
        contact_id: data.contact_id,
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
