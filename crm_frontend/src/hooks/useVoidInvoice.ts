import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

interface VoidInvoiceData {
  invoice_id: number
  reason: string
}

/**
 * Void an invoice we issued.
 *
 * The serial stays: the row records when and why instead of disappearing, and
 * the server refuses the three cases it cannot honour - an invoice we did not
 * issue, one already voided, and one with money against it.
 */
export function useVoidInvoice() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: VoidInvoiceData) => {
      const response = await api.post(`/finance/invoices/${data.invoice_id}/void`, {
        reason: data.reason,
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
