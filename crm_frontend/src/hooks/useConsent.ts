import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type ConsentStatus = {
  status: 'granted' | 'revoked' | 'none'
  basis: string | null
  /** Where the yes came from: inbound, website, in_person, import, other. */
  source: string | null
  wording: string | null
  at: string | null
  actor_id: number | null
}

export type ConsentSummary = Record<'whatsapp' | 'email' | 'sms', Record<'enquiry' | 'service' | 'marketing', ConsentStatus>>

/** Every purpose on every channel for one customer, as the server holds it. */
export function useConsent(contactId: number | null) {
  return useQuery({
    queryKey: ['consent', contactId],
    queryFn: async (): Promise<ConsentSummary> => {
      const { data } = await api.get(`/contacts/${contactId}/consent`)
      return data
    },
    enabled: contactId !== null,
    retry: false,
  })
}

export function useRecordConsent(contactId: number | null) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (input: {
      channel: 'whatsapp' | 'email' | 'sms'
      purpose: 'enquiry' | 'service' | 'marketing'
      action: 'granted' | 'revoked'
      source?: string
      wording?: string
      note?: string
    }) => {
      const { data } = await api.post(`/contacts/${contactId}/consent`, input)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['consent', contactId] })
    },
  })
}
