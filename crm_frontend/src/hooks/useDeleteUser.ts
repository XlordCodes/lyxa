import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { TENANT_USERS_QUERY_KEY } from './useTenantUsers'
import { passwordHeaders } from '@/lib/confirm-password'

export interface DeleteUserInput {
  userId: number
  /** The caller's own password, asked for by the screen that called this. */
  password: string
}

export function useDeleteUser() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ userId, password }: DeleteUserInput): Promise<void> => {
      await api.delete(`/auth/users/${userId}`, { headers: passwordHeaders(password) })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: TENANT_USERS_QUERY_KEY })
    }
  })
}
