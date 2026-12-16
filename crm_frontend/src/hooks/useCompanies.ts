import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type Company = {
  id: number
  name: string
  domain: string | null
  website: string | null
  notes: string | null
  contact_count: number
}

export type CompanyContact = {
  contact_id: number
  name: string
  email: string | null
  phone: string | null
  title: string | null
  is_primary: boolean
}

export type CompanyDetail = Company & { contacts: CompanyContact[] }

export function useCompanies(query?: string) {
  return useQuery({
    queryKey: ['companies', query ?? ''],
    queryFn: async (): Promise<Company[]> => {
      const { data } = await api.get('/companies', { params: query ? { query } : {} })
      return data
    },
    retry: false,
  })
}

/** The firms one person is at. Asked from the contact, not the company. */
export function useContactCompanies(contactId: number | null) {
  return useQuery({
    queryKey: ['companies', 'for-contact', contactId],
    queryFn: async (): Promise<Company[]> => {
      const { data } = await api.get(`/contacts/${contactId}/companies`)
      return data
    },
    enabled: contactId !== null,
    retry: false,
  })
}

export function useCompany(id: number | null) {
  return useQuery({
    queryKey: ['companies', 'detail', id],
    queryFn: async (): Promise<CompanyDetail> => {
      const { data } = await api.get(`/companies/${id}`)
      return data
    },
    enabled: id !== null,
    retry: false,
  })
}

export function useCreateCompany() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (draft: { name: string; domain?: string }): Promise<Company> => {
      const { data } = await api.post('/companies', draft)
      return data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['companies'] }),
  })
}

export function useLinkContact(companyId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (contactId: number): Promise<CompanyDetail> => {
      const { data } = await api.post(`/companies/${companyId}/contacts`, { contact_id: contactId })
      return data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['companies'] }),
  })
}

export function useUnlinkContact(companyId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (contactId: number): Promise<CompanyDetail> => {
      const { data } = await api.delete(`/companies/${companyId}/contacts/${contactId}`)
      return data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['companies'] }),
  })
}
