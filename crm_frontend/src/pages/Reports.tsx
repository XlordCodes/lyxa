import { ArrowDownRight, ArrowUpRight } from 'lucide-react'
import { useSalesSummary, type MonthlyRevenue, type SalesSummary } from '@/hooks/useSalesSummary'
import { formatMoneyFromCents } from '@/lib/money'
import { ListState } from '@/components/ui/list-state'
import { ReportBuilderCard } from '@/components/reports/ReportBuilderCard'

/*
  Reports: the questions somebody selling asks on a Monday morning.

  Money in, money owed, the pipeline, the customers who pay, and what became of
  the quotes we sent. Every figure comes from /analytics/sales-summary, which
  counts one workspace only; nothing here is computed in the browser, so a
  number on this screen cannot disagree with the same number in the API.

  A currency is a fact: money in another currency is listed beside the totals
  and never added into them, and a workspace without the deals module has no
  pipeline card at all rather than a pipeline of zero.
*/

const MONTH_LABEL = new Intl.DateTimeFormat('en-US', { month: 'short', year: '2-digit' })

function monthLabel(month: string): string {
  const [year, index] = month.split('-').map(Number)
  if (!year || !index) return month
  return MONTH_LABEL.format(new Date(Date.UTC(year, index - 1, 1)))
}

function change(current: number, previous: number): number | null {
  if (!previous) return null
  return Math.round(((current - previous) / previous) * 100)
}

function Panel({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-line bg-surface p-3">
      <header className="mb-2 flex items-baseline justify-between gap-2">
        <h2 className="text-[13px] font-medium text-ink">{title}</h2>
        {note ? <span className="text-[11px] text-ink-4">{note}</span> : null}
      </header>
      {children}
    </section>
  )
}

function Figure({
  label,
  value,
  delta,
  note,
}: {
  label: string
  value: string
  /** Percentage change on the same month last year, when there is one to show. */
  delta?: number | null
  /** What the number is, in a few words, when a comparison does not apply. */
  note?: string
}) {
  const tone = delta == null ? 'text-ink-4' : delta >= 0 ? 'text-positive' : 'text-risk'
  const Icon = delta == null ? null : delta >= 0 ? ArrowUpRight : ArrowDownRight
  return (
    <div className="rounded-md border border-line bg-surface p-3">
      <div className="text-micro font-medium text-ink-3">{label}</div>
      <div className="mt-1 text-[25px] leading-[30px] font-medium tracking-[-0.025em] text-ink tabular-nums">
        {value}
      </div>
      {delta != null && Icon ? (
        <div className={`mt-1 flex items-center gap-1 text-[11px] leading-4 ${tone}`}>
          <Icon className="size-3" strokeWidth={1.5} />
          <span className="tabular-nums">{Math.abs(delta)}%</span>
          <span className="text-ink-4">against the same month last year</span>
        </div>
      ) : (
        <div className="mt-1 text-[11px] leading-4 text-ink-4">{note ?? 'no figure for the same month last year'}</div>
      )}
    </div>
  )
}

function RevenueBars({ months, currency }: { months: MonthlyRevenue[]; currency: string }) {
  const peak = Math.max(1, ...months.map((m) => Math.max(m.invoiced_cents, m.collected_cents)))
  return (
    <div className="flex items-end gap-1.5" role="img" aria-label="Invoiced and collected, by month">
      {months.map((month) => (
        <div key={month.month} className="flex min-w-0 flex-1 flex-col items-center gap-1">
          <div className="flex h-[96px] w-full items-end justify-center gap-0.5">
            <div
              className="w-1/2 rounded-t-[2px] bg-ink-4/40"
              style={{ height: `${Math.max(2, (month.invoiced_cents / peak) * 96)}px` }}
              title={`Invoiced ${formatMoneyFromCents(month.invoiced_cents, currency)}`}
            />
            <div
              className="w-1/2 rounded-t-[2px] bg-accent"
              style={{ height: `${Math.max(2, (month.collected_cents / peak) * 96)}px` }}
              title={`Collected ${formatMoneyFromCents(month.collected_cents, currency)}`}
            />
          </div>
          <span className="truncate text-[10px] text-ink-4">{monthLabel(month.month)}</span>
        </div>
      ))}
    </div>
  )
}

function AgingRow({ label, cents, currency }: { label: string; cents: number; currency: string }) {
  return (
    <tr className="border-t border-line">
      <td className="py-1.5 pr-2 text-[12px] text-ink-2">{label}</td>
      <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">
        {formatMoneyFromCents(cents, currency)}
      </td>
    </tr>
  )
}

function Body({ summary }: { summary: SalesSummary }) {
  const { currency } = summary
  const invoicedDelta = change(summary.this_month.invoiced_cents, summary.same_month_last_year.invoiced_cents)
  const collectedDelta = change(
    summary.this_month.collected_cents,
    summary.same_month_last_year.collected_cents,
  )

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Figure
          label="Invoiced this month"
          value={formatMoneyFromCents(summary.this_month.invoiced_cents, currency)}
          delta={invoicedDelta}
        />
        <Figure
          label="Collected this month"
          value={formatMoneyFromCents(summary.this_month.collected_cents, currency)}
          delta={collectedDelta}
        />
        <Figure
          label="Owed to us"
          value={formatMoneyFromCents(summary.receivables.total_cents, currency)}
          note={`${summary.receivables.invoice_count} open ${summary.receivables.invoice_count === 1 ? 'invoice' : 'invoices'}`}
        />
        <Figure
          label="Quotes accepted"
          value={`${summary.quotes.conversion_percent}%`}
          note={`${summary.quotes.accepted} of ${summary.quotes.sent} sent`}
        />
      </div>

      {summary.revenue_in_other_currencies.length > 0 ? (
        <p className="text-[11px] leading-4 text-ink-4">
          Collected in another currency, not added to the totals above:{' '}
          {summary.revenue_in_other_currencies
            .map((row) => formatMoneyFromCents(row.amount_cents, row.currency))
            .join(', ')}
          .
        </p>
      ) : null}

      <Panel title="Invoiced and collected" note="last 12 months">
        <RevenueBars months={summary.months} currency={currency} />
        <div className="mt-2 flex items-center gap-3 text-[10px] text-ink-4">
          <span className="flex items-center gap-1">
            <span className="inline-block size-2 rounded-[1px] bg-ink-4/40" /> invoiced
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block size-2 rounded-[1px] bg-accent" /> collected
          </span>
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Panel title="What is owed" note={`${summary.receivables.invoice_count} open invoices`}>
          <table className="w-full">
            <tbody>
              <AgingRow label="Not yet due" cents={summary.receivables.current_cents} currency={currency} />
              <AgingRow label="1 to 30 days late" cents={summary.receivables.days_1_30_cents} currency={currency} />
              <AgingRow label="31 to 60 days late" cents={summary.receivables.days_31_60_cents} currency={currency} />
              <AgingRow label="61 to 90 days late" cents={summary.receivables.days_61_90_cents} currency={currency} />
              <AgingRow label="Over 90 days late" cents={summary.receivables.over_90_cents} currency={currency} />
            </tbody>
          </table>
        </Panel>

        <Panel title="Customers who paid the most" note="last 12 months">
          {summary.top_customers.length === 0 ? (
            <p className="py-2 text-[12px] text-ink-4">No payments recorded in the last 12 months.</p>
          ) : (
            <ul className="flex flex-col">
              {summary.top_customers.map((customer) => (
                <li
                  key={customer.contact_id}
                  className="flex items-center justify-between gap-2 border-t border-line py-1.5 first:border-t-0"
                >
                  <span className="truncate text-[12px] text-ink-2">{customer.name}</span>
                  <span className="text-[12px] text-ink tabular-nums">
                    {formatMoneyFromCents(customer.collected_cents, currency)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        {summary.pipeline ? (
          <Panel
            title="Pipeline by stage"
            note={
              summary.pipeline_weighted_cents == null
                ? undefined
                : `${formatMoneyFromCents(summary.pipeline_weighted_cents, currency)} weighted`
            }
          >
            <table className="w-full">
              <tbody>
                {summary.pipeline.map((stage) => (
                  <tr key={stage.stage} className="border-t border-line first:border-t-0">
                    <td className="py-1.5 pr-2 text-[12px] capitalize text-ink-2">{stage.stage}</td>
                    <td className="py-1.5 pr-2 text-right text-[12px] text-ink-4 tabular-nums">
                      {stage.deal_count}
                    </td>
                    <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">
                      {formatMoneyFromCents(stage.value_cents, currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        ) : null}

        <Panel title="Quotes" note="all time">
          <table className="w-full">
            <tbody>
              <tr className="border-t border-line first:border-t-0">
                <td className="py-1.5 pr-2 text-[12px] text-ink-2">Sent to a customer</td>
                <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">{summary.quotes.sent}</td>
              </tr>
              <tr className="border-t border-line">
                <td className="py-1.5 pr-2 text-[12px] text-ink-2">Accepted</td>
                <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">{summary.quotes.accepted}</td>
              </tr>
              <tr className="border-t border-line">
                <td className="py-1.5 pr-2 text-[12px] text-ink-2">Declined</td>
                <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">{summary.quotes.declined}</td>
              </tr>
              <tr className="border-t border-line">
                <td className="py-1.5 pr-2 text-[12px] text-ink-2">Value accepted</td>
                <td className="py-1.5 text-right text-[12px] text-ink tabular-nums">
                  {formatMoneyFromCents(summary.quotes.accepted_cents, currency)}
                </td>
              </tr>
            </tbody>
          </table>
        </Panel>
      </div>
    </div>
  )
}

export default function Reports() {
  const { data, isLoading, error, refetch, isFetching } = useSalesSummary()

  const status = isLoading ? 'loading' : error ? 'error' : !data ? 'empty' : 'ready'

  return (
    <div className="flex h-full flex-col gap-3 overflow-auto p-[18px]">
      <div className="mx-auto w-full max-w-[1200px]">
        <header className="mb-3">
          <h1 className="text-[15px] font-medium text-ink">Reports</h1>
          <p className="mt-0.5 text-[12px] text-ink-4">
            Money in, money owed, the pipeline, and what became of the quotes you sent.
          </p>
        </header>
        <ListState
          status={status}
          noun="the sales summary"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          emptyTitle="No sales summary yet"
          emptyBody="This appears once the workspace has invoices, payments or quotes."
        >
          {data ? <Body summary={data} /> : null}
        </ListState>

        {/* The fixed reports answer the common questions; this is for the ones
            nobody wrote a route for. */}
        <div className="mt-4">
          <ReportBuilderCard />
        </div>
      </div>
    </div>
  )
}
