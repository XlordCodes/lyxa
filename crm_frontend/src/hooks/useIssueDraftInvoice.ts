import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export interface IssueDraftLine {
  item_id: number
  hsn_sac: string
  unit: string
  tax_rate_bp: number
}

interface IssueDraftData {
  invoice_id: number
  items: IssueDraftLine[]
  due_date?: string | null
}

/**
 * Issue a draft that is already in the register.
 *
 * A draft has no serial and no tax document, so it can take no payment and
 * nothing can be chased against it. Issuing it goes through the same tax and the
 * same serial as creating and issuing in one step; the body carries only the
 * Rule 46 details the draft form does not ask for.
 */
export function useIssueDraftInvoice() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: IssueDraftData) => {
      const response = await api.post(`/finance/invoices/${data.invoice_id}/issue`, {
        items: data.items,
        ...(data.due_date ? { due_date: data.due_date } : {}),
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
