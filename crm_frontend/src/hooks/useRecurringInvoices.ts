import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type RecurringLine = {
  id?: number
  description: string
  quantity: string
  unit_price: string
  hsn_sac?: string | null
  unit?: string | null
  tax_rate_bp?: number
}

export type RecurringRun = {
  run_on: string
  status: 'issued' | 'failed' | 'skipped'
  invoice_id: number | null
  detail: string | null
}

export type RecurringSchedule = {
  id: number
  name: string
  contact_id: number
  contact_name: string | null
  frequency: 'weekly' | 'monthly' | 'quarterly' | 'yearly'
  interval_count: number
  start_on: string
  next_run_on: string
  end_on: string | null
  due_in_days: number
  send_email: boolean
  status: 'active' | 'paused' | 'ended'
  last_error: string | null
  last_invoice_id: number | null
  is_due: boolean
  total: string
}

export type RecurringDetail = RecurringSchedule & { items: RecurringLine[]; runs: RecurringRun[] }

export type RecurringInput = {
  name: string
  contact_id: number
  frequency: RecurringSchedule['frequency']
  interval_count: number
  start_on: string
  due_in_days: number
  send_email: boolean
  items: RecurringLine[]
}

export function useRecurringInvoices() {
  return useQuery({
    queryKey: ['recurring-invoices'],
    queryFn: async (): Promise<RecurringSchedule[]> => {
      const { data } = await api.get('/finance/recurring-invoices')
      return data
    },
    retry: false,
  })
}

export function useRecurringInvoice(id: number | null) {
  return useQuery({
    queryKey: ['recurring-invoices', id],
    queryFn: async (): Promise<RecurringDetail> => {
      const { data } = await api.get(`/finance/recurring-invoices/${id}`)
      return data
    },
    enabled: id !== null,
    retry: false,
  })
}

function invalidate(queryClient: ReturnType<typeof useQueryClient>) {
  queryClient.invalidateQueries({ queryKey: ['recurring-invoices'] })
  queryClient.invalidateQueries({ queryKey: ['invoices'] })
}

export function useCreateRecurringInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: RecurringInput): Promise<RecurringDetail> => {
      const { data } = await api.post('/finance/recurring-invoices', payload)
      return data
    },
    onSuccess: () => invalidate(queryClient),
  })
}

export function useUpdateRecurringInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      id,
      patch,
    }: {
      id: number
      patch: Partial<RecurringInput> & { status?: RecurringSchedule['status'] }
    }): Promise<RecurringDetail> => {
      const { data } = await api.patch(`/finance/recurring-invoices/${id}`, patch)
      return data
    },
    onSuccess: () => invalidate(queryClient),
  })
}

export function useEndRecurringInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number): Promise<RecurringSchedule> => {
      const { data } = await api.delete(`/finance/recurring-invoices/${id}`)
      return data
    },
    onSuccess: () => invalidate(queryClient),
  })
}

/** Issue this month's invoice now, rather than waiting for the sweep. */
export function useRunRecurringInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number): Promise<RecurringDetail> => {
      const { data } = await api.post(`/finance/recurring-invoices/${id}/run-now`)
      return data
    },
    onSuccess: () => invalidate(queryClient),
  })
}
