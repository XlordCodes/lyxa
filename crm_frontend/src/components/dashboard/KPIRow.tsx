import { useDashboardKPIs } from '@/hooks/useDashboardKPIs';
import { Users, User, TrendingUp, Wallet, type LucideIcon } from 'lucide-react';
import { Skeleton } from '@/components/ui/skeleton';
import { ListState } from '@/components/ui/list-state';
import { formatMoneyFromCents } from '@/lib/money';
import { Link } from 'react-router-dom';

/*
  KPI row, per DESIGN.md section 7.
  Label at micro in ink-3, value tabular at 25px, hairline border, e1 at most.
  No coloured card backgrounds, no icons above 14px.

  The sparkline shown in DESIGN.md's preview is optional and is not wired
  here: /analytics/dashboard returns totals only, and a chart drawn from
  invented points would be a lie on a screen people make decisions from.
*/

interface KpiCardProps {
  label: string
  value: string
  icon: LucideIcon
  /** A short line under the value, used when the number needs a caveat. */
  note?: string
  /** Where the number lives, when there is a screen that shows it. */
  to?: string
}

function KpiCard({ label, value, icon: Icon, note, to }: KpiCardProps) {
  const body = (
    <>
      <div className="flex items-center justify-between">
        <span className="text-micro font-medium text-ink-3">{label}</span>
        <Icon className="size-3.5 text-ink-4" strokeWidth={1.5} />
      </div>
      <div className="mt-1 text-[25px] leading-[30px] font-medium tracking-[-0.025em] text-ink tabular-nums">
        {value}
      </div>
      {note ? <div className="mt-1 text-[11px] leading-4 text-ink-4">{note}</div> : null}
    </>
  )

  // A number with a screen behind it is a door. A number with nowhere to go
  // stays a plain card rather than looking clickable and doing nothing.
  //
  // No aria-label on the door: its name is the text on it. It used to say
  // "Open the screen behind Deals", which is not what a person reads there,
  // and the two drift apart the moment the tile's text changes.
  if (to) {
    return (
      <Link
        to={to}
        className="rounded-md border border-line bg-panel px-3.5 pb-3 pt-3 shadow-e1 transition-shadow hover:shadow-e2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        {body}
      </Link>
    )
  }

  return (
    <div className="rounded-md border border-line bg-panel px-3.5 pb-3 pt-3 shadow-e1">
      {body}
    </div>
  )
}

interface KpiMetric {
    label: string
    value?: string | number
    note?: string
    icon: LucideIcon
    to?: string
}

function KpiSkeleton() {
  return (
    <div className="rounded-md border border-line bg-panel px-3.5 pb-3 pt-3 shadow-e1">
      <div className="flex items-center justify-between">
        <Skeleton className="h-2.5 w-24" />
        <Skeleton className="size-3.5 rounded-full" />
      </div>
      <Skeleton className="mt-2.5 h-5 w-20" />
    </div>
  )
}

export function KPIRow() {
    const { data, isLoading, isError, error, isFetching, refetch } = useDashboardKPIs();

    const currency = data?.currency || 'USD'
    // Payments received in a currency other than the workspace's own cannot be
    // added to this total without an exchange rate nobody has set, so they are
    // named under it instead of being dropped or silently added.
    const otherCurrencies = data?.revenue_in_other_currencies ?? []
    const otherNote = otherCurrencies.length
        ? `plus ${otherCurrencies.map((o) => formatMoneyFromCents(o.amount_cents, o.currency)).join(', ')} in other currencies`
        : undefined

    const metrics: KpiMetric[] = [
        { label: 'Total contacts', value: data?.total_contacts, icon: Users },
        { label: 'Team members', value: data?.total_users, icon: User },
        // The deals card exists only when the workspace has the deals module:
        // the API reports null rather than zero, because zero would say the
        // pipeline is empty and a retailer has no pipeline at all.
        // Deals have no status column yet, so "active" was a claim we could not
        // keep: the number was every deal ever created. Label the count for what
        // it is until the backend can tell an open deal from a closed one.
        ...(data?.total_deals === null || data?.total_deals === undefined
            ? []
            : [{ label: 'Deals', value: data.total_deals, icon: TrendingUp, to: '/deals' } as KpiMetric]),
        {
            // Money received in the window, not the value of deals opened in
            // it. A deal in the pipeline has paid nothing, and this card used
            // to show a hardcoded dollar sign over rupees.
            label: 'Revenue, 30 days',
            value: formatMoneyFromCents(data?.revenue_last_30_days_cents ?? 0, currency),
            note: otherNote,
            // A wallet, not a dollar sign: the card is in the workspace's
            // currency and a $ glyph over rupees is the same lie the value
            // used to tell.
            icon: Wallet,
        },
    ];

    if (isLoading) {
        return (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
                {[...Array(4)].map((_, i) => <KpiSkeleton key={i} />)}
            </div>
        );
    }

    // A failed totals call used to render four zeroes, which reads as "this
    // workspace has no contacts, no deals and no revenue" rather than "the
    // request failed". Say which one happened.
    if (isError) {
        return (
            <ListState
                status="error"
                noun="the workspace totals"
                error={error}
                onRetry={() => refetch()}
                retrying={isFetching}
            />
        );
    }

    return (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
            {metrics.map((metric) => (
                <KpiCard
                    key={metric.label}
                    label={metric.label}
                    value={metric.value?.toLocaleString() ?? '—'}
                    note={metric.note}
                    icon={metric.icon}
                    to={metric.to}
                />
            ))}
        </div>
    );
}
