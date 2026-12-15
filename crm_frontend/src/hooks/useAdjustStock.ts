import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export interface StockAdjustmentInput {
  product_id: number
  qty: number
  reason: string
  reference_id?: string
}

/**
 * Move stock in or out by hand.
 *
 * The server takes a positive qty for a restock and a negative one for damage or
 * a correction, writes the audit entry and raises the low-stock event itself, so
 * this hook only has to carry the three fields the reason needs.
 */
export function useAdjustStock() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ product_id, ...body }: StockAdjustmentInput) => {
      const response = await api.post(`/inventory/products/${product_id}/adjust`, body)
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['products'] })
    },
  })
}
