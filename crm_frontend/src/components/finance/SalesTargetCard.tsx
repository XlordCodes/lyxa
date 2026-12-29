// src/components/finance/SalesTargetCard.tsx
/**
 * The number the workspace is trying to sell this quarter, and what it has
 * actually won.
 *
 * What this replaces: a weighted forecast with nothing to compare it to. The card
 * says the target, what has been won against it and how far along that is, and
 * where there is no target it offers to set one rather than showing an empty
 * space.
 *
 * Two things it refuses to do. It does not compute the percentage - the server
 * answers that, so this card and a report cannot disagree about the same target.
 * And it does not hide the won deals that carry no closing date: it says how many
 * there are, because "we hit the number" is a different sentence when the number
 * is missing rows.
 */
import { useState } from 'react'
import { Target } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { formatMoney } from '@/lib/money'
import { useSetTarget, useTargetProgress } from '@/hooks/useSalesTargets'
import type { TargetProgress } from '@/hooks/useSalesTargets'

/** The current calendar month, which is the period the card sets by default. */
function thisMonth() {
  const today = new Date()
  const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1))
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0))
  return { start: start.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) }
}

function current(rows: TargetProgress[] | undefined): TargetProgress | null {
  if (!rows || rows.length === 0) return null
  const { start } = thisMonth()
  // The newest target whose period contains today; otherwise the newest one, so a
  // workspace that has only set last quarter's still sees it rather than nothing.
  const covering = rows.find((row) => row.period_start <= start && row.period_end >= start)
  return covering ?? rows[0]
}

export function SalesTargetCard() {
  const { data, isLoading } = useTargetProgress()
  const setTarget = useSetTarget()
  const [open, setOpen] = useState(false)
  const [amount, setAmount] = useState('')
  const [error, setError] = useState<string | null>(null)

  const target = current(data)
  const period = thisMonth()

  const submit = () => {
    const value = Math.round(Number(amount) * 100)
    if (!Number.isFinite(value) || value <= 0) {
      setError('Give the target an amount above zero.')
      return
    }
    setTarget.mutate(
      {
        period_start: period.start,
        period_end: period.end,
        amount_cents: value,
      },
      {
        onSuccess: () => {
          setOpen(false)
          setAmount('')
          setError(null)
        },
        onError: () => setError('Not saved. The server refused it.'),
      },
    )
  }

  if (isLoading) return null

  return (
    <div className="bg-panel rounded-md shadow-e1 p-6 mb-8 border border-transparent">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2 bg-accent-quiet rounded-sm text-accent-ink">
            <Target className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-sm font-medium text-ink-3">Sales target</h3>
            {target ? (
              <p className="text-micro text-ink-3">
                {target.period_start} to {target.period_end}
              </p>
            ) : (
              <p className="text-micro text-ink-3">Nothing set for this month yet</p>
            )}
          </div>
        </div>
        <Button variant="ghost" className="h-9 rounded-md" onClick={() => setOpen(true)}>
          {target ? 'Change target' : 'Set a target'}
        </Button>
      </div>

      {target ? (
        <div className="mt-4">
          <p className="text-3xl font-semibold text-ink">
            {formatMoney(target.achieved_cents / 100, target.currency)}
            <span className="ml-2 text-sm font-normal text-ink-3">
              of {formatMoney(target.amount_cents / 100, target.currency)} · {target.percent}%
            </span>
          </p>
          <div
            className="mt-3 h-2 w-full rounded-sm bg-sunken overflow-hidden"
            role="progressbar"
            aria-valuenow={target.percent}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Target achieved"
          >
            <div
              className="h-full bg-accent-ink"
              style={{ width: `${Math.min(Math.max(target.percent, 0), 100)}%` }}
            />
          </div>
          <p className="mt-2 text-micro text-ink-3">
            {target.remaining_cents > 0
              ? `${formatMoney(target.remaining_cents / 100, target.currency)} still to sell this period.`
              : 'The target is met.'}
          </p>
          {target.won_deals_without_a_date > 0 ? (
            <p className="mt-1 text-micro text-ink-3" role="status">
              {target.won_deals_without_a_date} won deal
              {target.won_deals_without_a_date === 1 ? ' has' : 's have'} no closing date, so{' '}
              {target.won_deals_without_a_date === 1 ? 'it counts' : 'they count'} in no period.
            </p>
          ) : null}
        </div>
      ) : null}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-[420px]">
          <DialogHeader>
            <DialogTitle>Sales target</DialogTitle>
            <DialogDescription>
              What this workspace is trying to sell from {period.start} to {period.end}. Setting it
              again replaces it - two targets for one period would be two answers.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 py-4">
            <Label htmlFor="target-amount">Amount</Label>
            <Input
              id="target-amount"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="500000"
              className="h-9"
            />
            {error ? (
              <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                {error}
              </p>
            ) : null}
          </div>
          <DialogFooter className="gap-2">
            <Button variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={setTarget.isPending || !amount.trim()}>
              {setTarget.isPending ? 'Saving...' : 'Save target'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
