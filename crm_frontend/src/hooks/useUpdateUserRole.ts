import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { TENANT_USERS_QUERY_KEY } from './useTenantUsers'
import { passwordHeaders } from '@/lib/confirm-password'

export interface UpdateUserRoleData {
  user_id: number
  role_name: string
  /** Changing what somebody can do is a transfer of authority, so it is confirmed. */
  password: string
}

export function useUpdateUserRole() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (data: UpdateUserRoleData) => {
      const response = await api.post(
        `/roles/users/${data.user_id}/assign`,
        { role_name: data.role_name },
        { headers: passwordHeaders(data.password) },
      )
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: TENANT_USERS_QUERY_KEY })
    }
  })
}
