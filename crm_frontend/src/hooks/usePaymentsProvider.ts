import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

/**
 * The workspace's own payment provider.
 *
 * There is no field here for a secret and there never will be: the API answers
 * only the key id and whether each secret is set, so a secret cannot reach the
 * browser after it has been typed once.
 */
export type PaymentsProvider = {
  provider: string
  key_id: string | null
  connected: boolean
  key_secret_set: boolean
  webhook_secret_set: boolean
  webhook_url: string
}

export type ConnectInput = {
  key_id: string
  key_secret?: string
  webhook_secret?: string
}

export function usePaymentsProvider() {
  return useQuery({
    queryKey: ['payments-provider'],
    queryFn: async (): Promise<PaymentsProvider> => {
      const { data } = await api.get('/finance/payments-provider')
      return data
    },
    retry: false,
  })
}

export function useConnectProvider() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: ConnectInput): Promise<PaymentsProvider> => {
      const { data } = await api.put('/finance/payments-provider', payload)
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['payments-provider'] })
    },
  })
}

export function useDisconnectProvider() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (): Promise<PaymentsProvider> => {
      const { data } = await api.delete('/finance/payments-provider')
      return data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['payments-provider'] })
    },
  })
}

/** The link for one invoice, asked for when somebody presses the action. */
export function useInvoicePayLink() {
  return useMutation({
    mutationFn: async (invoiceId: number): Promise<string> => {
      const { data } = await api.get(`/finance/invoices/${invoiceId}/pay-link`)
      return data.url
    },
  })
}

/**
 * Call back every link sent for one invoice, and get the new one.
 *
 * The answer carries the replacement rather than making the caller ask again:
 * a business cancels a link because it went to the wrong address, so the next
 * thing it needs is the link for the right one. The invoices list is refetched
 * because the row's link state is the invoice's, not this screen's.
 */
export function useRevokePayLink() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (invoiceId: number): Promise<string> => {
      const { data } = await api.post(`/finance/invoices/${invoiceId}/pay-link/revoke`)
      return data.url
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
    },
  })
}
