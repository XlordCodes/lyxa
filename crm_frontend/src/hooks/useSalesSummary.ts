import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'

export const SALES_SUMMARY_QUERY_KEY = ['salesSummary']

export interface MonthlyRevenue {
  month: string
  invoiced_cents: number
  collected_cents: number
}

export interface StageValue {
  stage: string
  deal_count: number
  value_cents: number
  weighted_cents: number
}

export interface TopCustomer {
  contact_id: number
  name: string
  collected_cents: number
}

export interface ReceivablesAging {
  current_cents: number
  days_1_30_cents: number
  days_31_60_cents: number
  days_61_90_cents: number
  over_90_cents: number
  total_cents: number
  invoice_count: number
}

export interface QuoteConversion {
  sent: number
  accepted: number
  declined: number
  conversion_percent: number
  quoted_cents: number
  accepted_cents: number
}

export interface SalesSummary {
  currency: string
  months: MonthlyRevenue[]
  this_month: MonthlyRevenue
  same_month_last_year: MonthlyRevenue
  /** Null, not empty, in a workspace without the deals module. */
  pipeline: StageValue[] | null
  pipeline_weighted_cents: number | null
  top_customers: TopCustomer[]
  receivables: ReceivablesAging
  quotes: QuoteConversion
  revenue_in_other_currencies: { currency: string; amount_cents: number }[]
}

export function useSalesSummary() {
  return useQuery({
    queryKey: SALES_SUMMARY_QUERY_KEY,
    queryFn: async (): Promise<SalesSummary> => {
      const response = await api.get('/analytics/sales-summary')
      return response.data
    },
    staleTime: 60_000,
  })
}
