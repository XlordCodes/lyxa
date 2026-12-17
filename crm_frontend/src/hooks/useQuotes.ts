import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { passwordHeaders } from '@/lib/confirm-password'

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
  /** How many times this offer has been changed. */
  revision: number
  /** When somebody told the product they had sent it. Null means nobody said. */
  last_sent_at: string | null
  /**
   * The quote changed after it was marked sent, so the copy the customer holds
   * may be out of date. The list row, the quote screen and anything that prints
   * the quote say so.
   */
  edited_since_sent: boolean
  /** The quote this one replaces, when it is a revision. */
  supersedes_id: number | null
  supersedes_number: string | null
  /** The revision that replaced this quote, so a screen can say so and link it. */
  superseded_by_id: number | null
  superseded_by_number: string | null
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

export function useUpdateQuote() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, revision, ...rest }: QuoteInput & { id: number; revision: number }) => {
      // The revision the screen read goes back with the change: a quote that has
      // moved on answers 409 instead of taking an edit that would overwrite it.
      const response = await api.put<QuoteDetail>(`/quotes/${id}`, { ...rest, revision })
      return response.data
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

/**
 * Start a new revision of a quote.
 *
 * An accepted quote is what the customer agreed to, so it never changes. The new
 * one is a draft that names it, which is how the old version stays readable and
 * the new one says where it came from.
 */
export function useReviseQuote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number): Promise<QuoteDetail> => {
      const { data } = await api.post(`/quotes/${id}/revise`)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
    },
  })
}

/**
 * Name the customer on an accepted quote that has nobody on it.
 *
 * The one change an accepted quote allows: it identifies the party and cannot
 * touch an amount. Without it a quote accepted with nobody on it can never
 * become an invoice.
 */
export function useAttachQuoteContact() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, contactId }: { id: number; contactId: number }): Promise<QuoteDetail> => {
      const { data } = await api.post(`/quotes/${id}/contact`, { contact_id: contactId })
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
    },
  })
}

/**
 * Throw away a draft quote that was never sent.
 *
 * The password goes in the header, the same as every other destructive action.
 */
export function useDiscardQuote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, password }: { id: number; password: string }) => {
      await api.delete(`/quotes/${id}`, { headers: passwordHeaders(password) })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['quotes'] })
    },
  })
}
