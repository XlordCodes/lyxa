import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuth } from '@/hooks/useAuth'

interface TenantUpdateInput {
  tenantId: number
  currency?: string
  name?: string
  message_retention_days?: number | null
  activity_retention_days?: number | null
  ai_context_ttl_hours?: number | null
  round_robin_leads?: boolean
  timezone?: string
  lead_assignment_fallback_user_id?: number | null
  // The workspace's own tax identity: what an issued invoice prints.
  legal_name?: string
  gstin?: string
  state_code?: string
  address_line1?: string
  address_line2?: string
  city?: string
  postal_code?: string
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
      // The tax identity is read through its own query on the finance side, so
      // a save here has to reach it or the card keeps showing the old values
      // and keeps saying nothing has been saved.
      queryClient.invalidateQueries({ queryKey: ['gst-supplier'] })
      queryClient.invalidateQueries({ queryKey: ['dashboardKPIs'] })
      await refreshUser?.()
    },
  })
}
