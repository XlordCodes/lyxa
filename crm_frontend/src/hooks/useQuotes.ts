import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type QuoteStatus = 'draft' | 'sent' | 'accepted' | 'declined' | 'expired'

export type Quote = {
  id: number
  number: string | null
  company_id: number | null
  contact_id: number | null
  status: QuoteStatus
  valid_until: string | null
  currency: string
  subtotal: string
  tax_total: string
  total_amount: string
  notes: string | null
  invoice_id: number | null
  is_expired: boolean
}

export type QuoteLine = {
  id?: number
  description: string
  quantity: string
  unit_price: string
  hsn_sac?: string | null
  unit?: string | null
  tax_rate_bp?: number
  taxable_value?: string | null
}

export type QuoteDetail = Quote & { items: QuoteLine[] }

export type QuoteInput = {
  contact_id?: number | null
  company_id?: number | null
  valid_until?: string | null
  notes?: string | null
  items: QuoteLine[]
}

export function useQuotes(status?: QuoteStatus | '') {
  return useQuery({
    queryKey: ['quotes', status ?? ''],
    queryFn: async (): Promise<Quote[]> => {
      const { data } = await api.get('/quotes', { params: status ? { status } : {} })
      return data
    },
    retry: false,
  })
}

export function useQuote(id: number | null) {
  return useQuery({
    queryKey: ['quotes', 'detail', id],
    queryFn: async (): Promise<QuoteDetail> => {
      const { data } = await api.get(`/quotes/${id}`)
      return data
    },
    enabled: id !== null,
    retry: false,
  })
}

export function useCreateQuote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: QuoteInput): Promise<QuoteDetail> => {
      const { data } = await api.post('/quotes', payload)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
    },
  })
}

export function useSetQuoteStatus() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, status }: { id: number; status: QuoteStatus }): Promise<Quote> => {
      const { data } = await api.patch(`/quotes/${id}/status`, { status })
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
    },
  })
}

/**
 * Turn an accepted quote into an invoice.
 *
 * The response is the quote, carrying `invoice_id`. The invoices list is
 * invalidated too: the new invoice exists the moment this succeeds, and a
 * Finance page that still shows the old list would look like the conversion
 * did nothing.
 */
export function useConvertQuote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number): Promise<Quote> => {
      const { data } = await api.post(`/quotes/${id}/convert`)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
