import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export const MFA_STATUS_QUERY_KEY = ['mfa-status']

export interface MfaStatus {
  enabled: boolean
  enabled_at: string | null
  recovery_codes_left: number
}

export interface Enrolment {
  secret: string
  otpauth_uri: string
}

export function useMfaStatus() {
  return useQuery({
    queryKey: MFA_STATUS_QUERY_KEY,
    queryFn: async (): Promise<MfaStatus> => {
      const response = await api.get('/auth/mfa/status')
      return response.data
    },
    staleTime: 30_000,
  })
}

export function useEnrolMfa() {
  return useMutation({
    mutationFn: async (): Promise<Enrolment> => {
      const response = await api.post('/auth/mfa/enrol')
      return response.data
    },
  })
}

export function useConfirmMfa() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (code: string): Promise<{ enabled: boolean; recovery_codes: string[] }> => {
      const response = await api.post('/auth/mfa/confirm', { code })
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MFA_STATUS_QUERY_KEY }),
  })
}

export function useDisableMfa() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (password: string): Promise<{ enabled: boolean }> => {
      const response = await api.post('/auth/mfa/disable', { password })
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MFA_STATUS_QUERY_KEY }),
  })
}
