import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

interface RecordPaymentData {
  invoice_id: number
  amount: number
}

export function useRecordPayment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: RecordPaymentData) => {
      const response = await api.post('/finance/payments', data)
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
