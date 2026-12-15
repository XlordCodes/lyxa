import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type PlannedReminder = {
  invoice_id: number
  invoice_number: string | null
  contact_id: number
  contact_name: string | null
  to_email: string
  step: number
  days_from_due: number
  due_on: string
  outstanding: string
  currency: string | null
  /** The subject and body as the customer reads them, rendered by the server. */
  subject: string
  body: string
}

export type Dunning = { enabled: boolean; planned: PlannedReminder[] }

/** The switch and the preview, from the same route: they cannot disagree. */
export function useDunning() {
  return useQuery({
    queryKey: ['dunning'],
    queryFn: async (): Promise<Dunning> => {
      const { data } = await api.get('/finance/dunning')
      return data
    },
    retry: false,
  })
}

export function useSetDunning() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (enabled: boolean): Promise<Dunning> => {
      const { data } = await api.patch('/finance/dunning', { enabled })
      return data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['dunning'] }),
  })
}

export function useStopChasing() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (invoiceId: number): Promise<Dunning> => {
      const { data } = await api.post(`/finance/invoices/${invoiceId}/chase`, { stopped: true })
      return data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['dunning'] }),
  })
}
