import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export const BILLING_QUERY_KEY = ['billing']

export interface PlanRow {
  id: string
  name: string
  seats_included: number
  blurb: string
  features: string[]
  current: boolean
}

export interface Billing {
  plan: PlanRow
  seats_used: number
  seats_people: number
  seats_pending: number
  seats_included: number
  seats_left: number
  // The AI answers this workspace may ask for in a day, as the routes count
  // them. 0 means the deployment sets no limit. It is not a plan figure: the
  // limiter enforces one number and this is that number.
  ai_calls_per_day: number
  plans: PlanRow[]
}

export function useBilling() {
  return useQuery({
    queryKey: BILLING_QUERY_KEY,
    queryFn: async (): Promise<Billing> => {
      const response = await api.get('/billing')
      return response.data
    },
    staleTime: 30_000,
  })
}

export function useChangePlan() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (plan: string): Promise<Billing> => {
      const response = await api.post('/billing/plan', { plan })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: BILLING_QUERY_KEY })
      // A plan change can make room for another person, so the team list and the
      // invitation button have to re-read it.
      queryClient.invalidateQueries({ queryKey: ['tenant-users'] })
    },
  })
}
