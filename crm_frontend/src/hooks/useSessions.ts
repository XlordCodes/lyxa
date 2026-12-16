import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export const SESSIONS_QUERY_KEY = ['sessions']

export interface DeviceSession {
  id: number
  user_agent: string | null
  ip_address: string | null
  created_at: string
  last_seen_at: string | null
  expires_at: string
  revoked_at: string | null
  current: boolean
}

export function useSessions() {
  return useQuery({
    queryKey: SESSIONS_QUERY_KEY,
    queryFn: async (): Promise<DeviceSession[]> => {
      const response = await api.get('/auth/sessions')
      return response.data
    },
    staleTime: 30_000,
  })
}

export function useEndSession() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => {
      await api.delete(`/auth/sessions/${id}`)
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: SESSIONS_QUERY_KEY }),
  })
}

export function useEndOtherSessions() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (): Promise<{ ended: number }> => {
      const response = await api.post('/auth/sessions/end-others')
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: SESSIONS_QUERY_KEY }),
  })
}
