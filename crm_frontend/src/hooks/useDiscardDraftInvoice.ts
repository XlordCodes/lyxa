import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { passwordHeaders } from '@/lib/confirm-password'

interface DiscardDraftData {
  invoice_id: number
  password: string
}

/**
 * Throw away a draft that was never issued.
 *
 * A draft has no serial, no tax document and cannot take a payment, so it is not
 * a record of anything: a draft made by mistake is removed rather than left in
 * the register forever. An issued invoice never reaches this call - the server
 * refuses it, and voiding is its only exit.
 */
export function useDiscardDraftInvoice() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: DiscardDraftData) => {
      await api.delete(`/finance/invoices/${data.invoice_id}`, {
        headers: passwordHeaders(data.password),
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
