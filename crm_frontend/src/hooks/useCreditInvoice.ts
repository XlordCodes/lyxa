// src/hooks/useCreditInvoice.ts
/**
 * Take money off an invoice.
 *
 * The invoice keeps its total: it is a document the customer holds. What changes
 * is what is still owed, which the server answers - the client does not do this
 * arithmetic, and it does not decide whether an amount is too large either. The
 * server refuses, and the dialog shows what it said.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import type { InvoiceResponse } from '@/types/finance'

export interface CreditInvoiceData {
  invoice_id: number
  amount: string
  reason: string
}

export function useCreditInvoice() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: CreditInvoiceData): Promise<InvoiceResponse> => {
      const response = await api.post(`/finance/invoices/${data.invoice_id}/credit-notes`, {
        amount: data.amount,
        reason: data.reason,
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
