import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuth } from '@/contexts/AuthContext'

interface TenantUpdateInput {
  tenantId: number
  currency?: string
  name?: string
  message_retention_days?: number | null
  activity_retention_days?: number | null
  ai_context_ttl_hours?: number | null
}

/**
 * Update workspace settings: its currency, name and message retention.
 *
 * After a currency change the profile is refetched as well: the code lives on
 * /auth/users/me, so every screen that formats money picks up the new one
 * without a reload.
 */
export function useUpdateTenant() {
  const queryClient = useQueryClient()
  const { refreshUser } = useAuth()

  return useMutation({
    mutationFn: async ({ tenantId, ...data }: TenantUpdateInput) => {
      const response = await api.patch(`/tenants/${tenantId}`, data)
      return response.data
    },
    onSuccess: async (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: ['tenant', variables.tenantId] })
      queryClient.invalidateQueries({ queryKey: ['dashboardKPIs'] })
      await refreshUser?.()
    },
  })
}
