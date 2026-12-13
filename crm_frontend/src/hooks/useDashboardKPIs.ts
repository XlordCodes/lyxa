import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'

export const DASHBOARD_KPI_QUERY_KEY = ['dashboardKPIs']

export interface RevenueInOtherCurrency {
  currency: string
  amount_cents: number
}

export interface DashboardKPIs {
  total_contacts: number
  total_users: number
  /** None in a workspace without the deals module: no pipeline to count. */
  total_deals: number | null
  active_deals: number | null
  /** Money received in the last 30 days, in the workspace currency. */
  revenue_last_30_days_cents: number
  /** Payments received in the window in some other currency, reported apart. */
  revenue_in_other_currencies: RevenueInOtherCurrency[]
  /** The workspace currency the total is expressed in. */
  currency: string
}

export function useDashboardKPIs() {
  return useQuery({
    queryKey: DASHBOARD_KPI_QUERY_KEY,
    queryFn: async (): Promise<DashboardKPIs> => {
      const response = await api.get('/analytics/dashboard/kpis')
      return response.data
    },
    staleTime: 60000, // 1 minute cache
    refetchOnMount: true,
    refetchOnWindowFocus: false,
    refetchInterval: 30000,
  })
}
