import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

/*
  Invitations nobody has accepted yet, and the control to withdraw one.

  The team card has always said it manages invitations, and the only thing an
  admin could do with a link they had mis-sent was resend it - which mints
  another one. Withdrawing is the other half of that promise, and it closes the
  link the person is holding.
*/

export type OpenInvite = {
    id: number
    email: string
    role_name: string | null
    expires_at: string
    created_at: string
}

export const OPEN_INVITES_QUERY_KEY = ['open-invites']

export function useOpenInvites(enabled = true) {
    return useQuery({
        queryKey: OPEN_INVITES_QUERY_KEY,
        queryFn: async (): Promise<OpenInvite[]> => {
            const response = await api.get('/auth/users/invites')
            return response.data
        },
        enabled,
    })
}

export function useRevokeInvite() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: async (inviteId: number) => {
            const response = await api.delete(`/auth/users/invites/${inviteId}`)
            return response.data as { revoked: boolean; invite_id: number }
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: OPEN_INVITES_QUERY_KEY })
        },
    })
}
