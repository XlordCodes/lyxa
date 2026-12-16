import { errorMessage } from '@/lib/pagination'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { useDunning, useSetDunning, useStopChasing } from '@/hooks/useDunning'

/**
 * Payment reminders: the switch, and exactly what would go out today.
 *
 * The list is the server's own plan for the next sweep, not a second guess at
 * it, so a workspace can read every message it is about to send before it agrees
 * to send any. Off is the default and stays off until somebody presses the
 * button here.
 */
export function DunningCard() {
  const dunning = useDunning()
  const setDunning = useSetDunning()
  const stopChasing = useStopChasing()

  const planned = dunning.data?.planned ?? []
  const enabled = dunning.data?.enabled ?? false

  const toggle = async () => {
    try {
      await setDunning.mutateAsync(!enabled)
      toast.success(enabled ? 'Payment reminders are off.' : 'Payment reminders are on.')
    } catch (error) {
      toast.error(errorMessage(error) || 'Could not change that setting.')
    }
  }

  const stop = async (invoiceId: number) => {
    try {
      await stopChasing.mutateAsync(invoiceId)
      toast.success('That invoice will not be chased again.')
    } catch (error) {
      toast.error(errorMessage(error) || 'Could not stop that one.')
    }
  }

  return (
    <section aria-label="Payment reminders" className="rounded-sm border border-line bg-panel p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-label font-medium text-ink">Payment reminders</h3>
          <p className="mt-1 text-micro text-ink-3">
            One email per unpaid invoice, a few days before it is due and then at 1, 7, 14 and 30
            days late. The last one also leaves a task for whoever owns the customer. Nothing is
            sent until you turn this on, and a marketing unsubscribe does not stop a bill - use
            "stop chasing" on an invoice instead.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-micro text-ink-2" data-testid="dunning-state">
            {enabled ? 'On' : 'Off'}
          </span>
          <Button
            type="button"
            size="sm"
            variant={enabled ? 'outline' : 'default'}
            onClick={toggle}
            disabled={setDunning.isPending || dunning.isLoading}
          >
            {enabled ? 'Turn reminders off' : 'Turn reminders on'}
          </Button>
        </div>
      </div>

      {dunning.isError ? (
        <p className="mt-3 text-micro text-ink-2">
          Could not read the reminders. {errorMessage(dunning.error)}{' '}
          <button type="button" className="underline" onClick={() => dunning.refetch()}>
            Try again
          </button>
        </p>
      ) : dunning.isLoading ? (
        <p className="mt-3 text-micro text-ink-3">Reading what is due…</p>
      ) : planned.length === 0 ? (
        <p className="mt-3 text-micro text-ink-2">
          Nothing to chase today. An invoice appears here on the day a reminder would go out.
        </p>
      ) : (
        <>
          <p className="mt-3 text-micro font-medium text-ink-2">
            {enabled ? 'Going out today' : 'Would go out today if this were on'}
          </p>
          <ul className="mt-1 divide-y divide-line">
            {planned.map((row) => (
              <li key={row.invoice_id} className="py-2">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-body text-ink">{row.contact_name || row.to_email}</span>
                  <span className="text-micro text-ink-3">{row.to_email}</span>
                  <button
                    type="button"
                    className="ml-auto text-micro text-ink-3 underline hover:text-ink"
                    aria-label={`Stop chasing invoice ${row.invoice_number ?? row.invoice_id}`}
                    disabled={stopChasing.isPending}
                    onClick={() => stop(row.invoice_id)}
                  >
                    Stop chasing
                  </button>
                </div>
                {/* The email itself, from the server, so what is judged here is
                    what the customer receives - not a summary of it. */}
                <p className="mt-1 text-label text-ink">{row.subject}</p>
                <p className="mt-1 whitespace-pre-line text-micro text-ink-2">{row.body}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
