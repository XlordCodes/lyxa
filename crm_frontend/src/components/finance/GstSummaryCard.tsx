// src/components/finance/GstSummaryCard.tsx
/**
 * Output tax for a period: what a GST return is filled from.
 *
 * The route has existed since the invoice lines started carrying a rate, and
 * nothing showed it - the numbers were reachable only with a hand-written query.
 * This is the screen: pick a period, read the totals and the split by rate.
 *
 * Two rules it follows. It never adds money up itself: every figure comes from
 * the server, which sums the invoice lines, because a screen that re-adds a
 * different way is a second answer to one question. And it says plainly when a
 * period holds no invoices, rather than showing a table of zeros that looks like
 * a period whose tax came to nothing.
 */
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import api from '@/lib/api'
import { formatIndianAmount } from '@/hooks/useSendInvoice'
import { errorMessage } from '@/lib/pagination'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

export interface GstRateRow {
  tax_rate_bp: number
  taxable_value: string | number
  cgst: string | number
  sgst: string | number
  igst: string | number
  tax: string | number
}

export interface GstSummary {
  from_date: string
  to_date: string
  invoice_count: number
  taxable_value: string | number
  cgst: string | number
  sgst: string | number
  igst: string | number
  tax_total: string | number
  by_rate: GstRateRow[]
}

type Period = 'this-month' | 'last-month'

/** The period as the route wants it: an inclusive start and an exclusive end. */
function bounds(period: Period): { from: Date; to: Date } {
  const now = new Date()
  const first = new Date(now.getFullYear(), now.getMonth(), 1)
  if (period === 'last-month') {
    return { from: new Date(now.getFullYear(), now.getMonth() - 1, 1), to: first }
  }
  return { from: first, to: new Date(now.getFullYear(), now.getMonth() + 1, 1) }
}

function rate(percent: number) {
  return `${(percent / 100).toFixed(percent % 100 === 0 ? 0 : 2)}%`
}

export function GstSummaryCard() {
  const [period, setPeriod] = useState<Period>('this-month')
  const { from, to } = useMemo(() => bounds(period), [period])

  const query = useQuery({
    queryKey: ['gst-summary', from.toISOString(), to.toISOString()],
    queryFn: async () =>
      (
        await api.get<GstSummary>('/finance/gst/summary', {
          params: { from_date: from.toISOString(), to_date: to.toISOString() },
        })
      ).data,
  })

  // The card sits above the invoice table, so a body it did not expect must not
  // take the page with it. Anything that is not a summary reads as nothing to
  // show; the table below is unaffected.
  const summary = query.data && Array.isArray(query.data.by_rate) ? query.data : null
  const rates = summary?.by_rate ?? []
  const nothing = Boolean(summary && summary.invoice_count === 0)

  return (
    <section className="mb-8 rounded-md border border-line bg-panel" aria-label="GST summary">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="text-body font-semibold text-ink">GST summary</h2>
        <div className="flex items-center gap-3">
          <span className="text-micro text-ink-3">
            {query.isLoading
              ? 'reading the invoices…'
              : query.isError
                ? 'could not be read'
                : nothing
                  ? 'no invoices in this period'
                  : `${summary?.invoice_count} invoice${summary?.invoice_count === 1 ? '' : 's'}`}
          </span>
          <div className="w-40">
            <Select value={period} onValueChange={(next) => setPeriod(next as Period)}>
              <SelectTrigger aria-label="Tax period">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="this-month">This month</SelectItem>
                <SelectItem value="last-month">Last month</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
      </div>

      {query.isError ? (
        <p className="px-4 py-3 text-label text-ink-2">
          The summary could not be read. {errorMessage(query.error) || 'Try the period again.'}
        </p>
      ) : nothing ? (
        <p className="px-4 py-3 text-label text-ink-2">
          No invoice was issued in this period, so there is no output tax to report.
        </p>
      ) : summary ? (
        <>
          <dl className="flex flex-wrap items-baseline gap-6 border-b border-line px-4 py-3">
            <div>
              <dt className="text-micro uppercase tracking-wide text-ink-3">Taxable value</dt>
              <dd className="font-mono text-[15px] text-ink">{formatIndianAmount(String(summary.taxable_value))}</dd>
            </div>
            <div>
              <dt className="text-micro uppercase tracking-wide text-ink-3">CGST</dt>
              <dd className="font-mono text-[15px] text-ink">{formatIndianAmount(String(summary.cgst))}</dd>
            </div>
            <div>
              <dt className="text-micro uppercase tracking-wide text-ink-3">SGST</dt>
              <dd className="font-mono text-[15px] text-ink">{formatIndianAmount(String(summary.sgst))}</dd>
            </div>
            <div>
              <dt className="text-micro uppercase tracking-wide text-ink-3">IGST</dt>
              <dd className="font-mono text-[15px] text-ink">{formatIndianAmount(String(summary.igst))}</dd>
            </div>
            <div>
              <dt className="text-micro uppercase tracking-wide text-ink-3">Tax</dt>
              <dd className="font-mono text-[15px] font-medium text-ink">{formatIndianAmount(String(summary.tax_total))}</dd>
            </div>
          </dl>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <caption className="sr-only">Output tax by rate</caption>
              <thead>
                <tr className="border-b border-line bg-panel-alt">
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Rate</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Taxable value</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">CGST</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">SGST</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">IGST</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Tax</th>
                </tr>
              </thead>
              <tbody>
                {rates.map((row) => (
                  <tr key={row.tax_rate_bp} className="border-b border-line last:border-b-0">
                    <td className="px-4 py-2.5 text-label text-ink">{rate(row.tax_rate_bp)}</td>
                    <td className="px-4 py-2.5 font-mono text-label text-ink-2">{formatIndianAmount(String(row.taxable_value))}</td>
                    <td className="px-4 py-2.5 font-mono text-label text-ink-2">{formatIndianAmount(String(row.cgst))}</td>
                    <td className="px-4 py-2.5 font-mono text-label text-ink-2">{formatIndianAmount(String(row.sgst))}</td>
                    <td className="px-4 py-2.5 font-mono text-label text-ink-2">{formatIndianAmount(String(row.igst))}</td>
                    <td className="px-4 py-2.5 font-mono text-label text-ink">{formatIndianAmount(String(row.tax))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </section>
  )
}
