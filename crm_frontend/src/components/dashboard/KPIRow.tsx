import { useDashboardKPIs } from '@/hooks/useDashboardKPIs';
import { Users, User, TrendingUp, DollarSign, type LucideIcon } from 'lucide-react';
import { Skeleton } from '@/components/ui/skeleton';
import { ListState } from '@/components/ui/list-state';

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
}

function KpiCard({ label, value, icon: Icon }: KpiCardProps) {
  return (
    <div className="rounded-md border border-line bg-panel px-3.5 pb-3 pt-3 shadow-e1">
      <div className="flex items-center justify-between">
        <span className="text-micro font-medium text-ink-3">{label}</span>
        <Icon className="size-3.5 text-ink-4" strokeWidth={1.5} />
      </div>
      <div className="mt-1 text-[25px] leading-[30px] font-medium tracking-[-0.025em] text-ink tabular-nums">
        {value}
      </div>
    </div>
  )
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

    const metrics = [
        { label: 'Total contacts', value: data?.total_contacts, icon: Users },
        { label: 'Team members', value: data?.total_users, icon: User },
        // Deals have no status column yet, so "active" was a claim we could not
        // keep: the number was every deal ever created. Label the count for what
        // it is until the backend can tell an open deal from a closed one.
        { label: 'Deals', value: data?.total_deals, icon: TrendingUp },
        {
            label: 'Revenue, 30 days',
            value: data?.total_revenue_cents ? `$${(data.total_revenue_cents / 100).toLocaleString()}` : '$0',
            icon: DollarSign,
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
                    icon={metric.icon}
                />
            ))}
        </div>
    );
}
