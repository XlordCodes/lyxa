// src/hooks/useSalesTargets.ts
/**
 * Sales targets: the number set for a period, and what has been won against it.
 *
 * The percentage and the gap are the server's answer, not this file's: a target
 * worked out twice is a target two screens can disagree about.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'

export interface TargetProgress {
  id: number
  owner_id: number | null
  period_start: string
  period_end: string
  currency: string
  amount_cents: number
  achieved_cents: number
  remaining_cents: number
  percent: number
  /** Won deals with no closing date: counted in no period, and said out loud. */
  won_deals_without_a_date: number
}

export interface SetTargetData {
  period_start: string
  period_end: string
  amount_cents: number
  currency?: string
}

export function useTargetProgress() {
  return useQuery({
    queryKey: ['sales-targets', 'progress'],
    queryFn: async (): Promise<TargetProgress[]> => {
      const response = await api.get('/sales/targets/progress')
      return response.data
    },
  })
}

export function useSetTarget() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: SetTargetData) => {
      const response = await api.post('/sales/targets', data)
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sales-targets'] })
    },
  })
}
