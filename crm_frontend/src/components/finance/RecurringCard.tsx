import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { StatusPill, type StatusTone } from '@/components/ui/status-pill'
import { useContacts } from '@/hooks/useContacts'
import {
  useCreateRecurringInvoice,
  useEndRecurringInvoice,
  useRecurringInvoices,
  useRunRecurringInvoice,
  useUpdateRecurringInvoice,
  type RecurringLine,
  type RecurringSchedule,
} from '@/hooks/useRecurringInvoices'
import { formatMoney } from '@/lib/money'
import { errorMessage } from '@/lib/pagination'

/**
 * Recurring invoices: what bills itself every month, and what happened last time.
 *
 * The list is the point. A standing instruction that stopped - because the
 * customer's address had no state, or because somebody paused it - is only safe
 * if the workspace can see that it stopped and why, so `last_error` is on the row
 * rather than hidden in a detail view.
 */

const TONE: Record<RecurringSchedule['status'], StatusTone> = {
  active: 'positive',
  paused: 'attention',
  ended: 'neutral',
}

function formatDay(value: string | null): string {
  if (!value) return 'no end date'
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

const CADENCE: Record<RecurringSchedule['frequency'], string> = {
  weekly: 'week',
  monthly: 'month',
  quarterly: 'quarter',
  yearly: 'year',
}

function cadenceText(schedule: RecurringSchedule): string {
  const unit = CADENCE[schedule.frequency]
  return schedule.interval_count === 1
    ? `Every ${unit}`
    : `Every ${schedule.interval_count} ${unit}s`
}

export function RecurringCard() {
  const schedules = useRecurringInvoices()
  const runNow = useRunRecurringInvoice()
  const update = useUpdateRecurringInvoice()
  const end = useEndRecurringInvoice()
  const [creating, setCreating] = useState(false)

  const rows = schedules.data ?? []

  const act = async (label: string, fn: () => Promise<unknown>) => {
    try {
      await fn()
      toast.success(label)
    } catch (caught) {
      // The server's sentence is the useful one: it names the address to fix, or
      // the invoice that already exists.
      toast.error(errorMessage(caught) || 'That did not work.')
    }
  }

  return (
    <section aria-label="Recurring invoices" className="rounded-sm border border-line bg-panel p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-label font-medium text-ink">Recurring invoices</h3>
          <p className="mt-1 text-micro text-ink-3">
            A standing instruction to bill the same lines on a cadence. Each run issues a real
            invoice through the same path as a hand-written one.
          </p>
        </div>
        <Button type="button" size="sm" onClick={() => setCreating((open) => !open)}>
          {creating ? 'Close' : 'New schedule'}
        </Button>
      </div>

      {creating ? <NewSchedule onDone={() => setCreating(false)} /> : null}

      {schedules.isError ? (
        <p className="mt-3 text-micro text-ink-2">
          Could not read the schedules. {errorMessage(schedules.error)}
        </p>
      ) : schedules.isLoading ? (
        <p className="mt-3 text-micro text-ink-3">Reading the schedules…</p>
      ) : rows.length === 0 ? (
        <p className="mt-3 text-micro text-ink-2">
          Nothing is billed on a cadence yet. A retainer or an AMC goes here once, and then it
          invoices itself.
        </p>
      ) : (
        <ul className="mt-3 divide-y divide-line">
          {rows.map((schedule) => (
            <li key={schedule.id} className="py-2">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <span className="text-body text-ink">{schedule.name}</span>
                <StatusPill tone={TONE[schedule.status]}>{schedule.status}</StatusPill>
                <span className="text-micro text-ink-3">
                  {schedule.contact_name ?? 'unknown customer'} · {cadenceText(schedule)}
                </span>
                <span className="ml-auto text-body text-ink">{formatMoney(schedule.total, 'INR')}</span>
              </div>
              <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 text-micro text-ink-3">
                <span>
                  {schedule.status === 'ended'
                    ? `ended ${formatDay(schedule.end_on)}`
                    : schedule.is_due
                      ? `due to run ${formatDay(schedule.next_run_on)}`
                      : `next run ${formatDay(schedule.next_run_on)}`}
                </span>
                {schedule.send_email ? <span>· emails the customer</span> : null}
                {schedule.last_invoice_id ? <span>· last invoice #{schedule.last_invoice_id}</span> : null}
              </div>
              {schedule.last_error ? (
                <p role="status" className="mt-1 rounded-sm border border-risk/30 bg-risk-quiet px-2 py-1 text-micro text-ink">
                  Stopped: {schedule.last_error}
                </p>
              ) : null}
              {schedule.status !== 'ended' ? (
                <div className="mt-1 flex flex-wrap gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={runNow.isPending}
                    onClick={() => act('Invoice issued.', () => runNow.mutateAsync(schedule.id))}
                  >
                    Run now
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={update.isPending}
                    onClick={() =>
                      act(schedule.status === 'active' ? 'Paused.' : 'Resumed.', () =>
                        update.mutateAsync({
                          id: schedule.id,
                          patch: { status: schedule.status === 'active' ? 'paused' : 'active' },
                        }),
                      )
                    }
                  >
                    {schedule.status === 'active' ? 'Pause' : 'Resume'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={end.isPending}
                    onClick={() => act('Ended.', () => end.mutateAsync(schedule.id))}
                  >
                    End
                  </Button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

type DraftLine = { description: string; quantity: string; unit_price: string; tax_percent: string }

const EMPTY_LINE: DraftLine = { description: '', quantity: '', unit_price: '', tax_percent: '' }

function NewSchedule({ onDone }: { onDone: () => void }) {
  const create = useCreateRecurringInvoice()
  const contacts = useContacts(1, 50, '')
  const [name, setName] = useState('')
  const [contactId, setContactId] = useState('')
  const [frequency, setFrequency] = useState<RecurringSchedule['frequency']>('monthly')
  const [intervalCount, setIntervalCount] = useState('1')
  const [startOn, setStartOn] = useState(new Date().toISOString().slice(0, 10))
  const [dueInDays, setDueInDays] = useState('15')
  const [sendEmail, setSendEmail] = useState(false)
  const [lines, setLines] = useState<DraftLine[]>([{ ...EMPTY_LINE }])
  const [error, setError] = useState<string | null>(null)

  const setLine = (index: number, patch: Partial<DraftLine>) => {
    setLines((current) => current.map((line, i) => (i === index ? { ...line, ...patch } : line)))
  }

  const submit = async () => {
    const items: RecurringLine[] = lines
      .filter((line) => line.description.trim() !== '' && line.unit_price.trim() !== '')
      .map((line) => ({
        description: line.description.trim(),
        quantity: line.quantity.trim() || '1',
        unit_price: line.unit_price.trim(),
        tax_rate_bp: Math.round(Number(line.tax_percent || '0') * 100),
      }))

    if (!name.trim()) {
      setError('Give the schedule a name, so the list is readable in six months.')
      return
    }
    if (!contactId) {
      setError('A schedule bills one customer, so pick the contact it is for.')
      return
    }
    if (items.length === 0) {
      setError('Add at least one line with a description and a price.')
      return
    }

    try {
      const created = await create.mutateAsync({
        name: name.trim(),
        contact_id: Number(contactId),
        frequency,
        interval_count: Number(intervalCount) || 1,
        start_on: startOn,
        due_in_days: Number(dueInDays) || 0,
        send_email: sendEmail,
        items,
      })
      toast.success(`${created.name} will bill ${created.contact_name ?? 'the customer'} ${cadenceText(created).toLowerCase()}.`)
      setError(null)
      onDone()
    } catch (caught) {
      setError(errorMessage(caught) || 'Could not save that schedule.')
    }
  }

  return (
    <form
      className="mt-3 space-y-3 rounded-sm border border-line bg-panel-alt p-3"
      onSubmit={(event) => {
        event.preventDefault()
        submit()
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="schedule-name" className="text-micro text-ink-2">
            Name
          </Label>
          <Input
            id="schedule-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Monthly retainer"
            className="h-8"
          />
        </div>
        <div>
          <Label htmlFor="schedule-contact" className="text-micro text-ink-2">
            Customer
          </Label>
          <select
            id="schedule-contact"
            value={contactId}
            onChange={(event) => setContactId(event.target.value)}
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">Choose a contact</option>
            {(contacts.data?.items ?? []).map((contact) => (
              <option key={contact.id} value={contact.id}>
                {contact.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <div>
          <Label htmlFor="schedule-frequency" className="text-micro text-ink-2">
            Repeats
          </Label>
          <select
            id="schedule-frequency"
            value={frequency}
            onChange={(event) => setFrequency(event.target.value as RecurringSchedule['frequency'])}
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="weekly">Weekly</option>
            <option value="monthly">Monthly</option>
            <option value="quarterly">Quarterly</option>
            <option value="yearly">Yearly</option>
          </select>
        </div>
        <div>
          <Label htmlFor="schedule-interval" className="text-micro text-ink-2">
            Every
          </Label>
          <Input
            id="schedule-interval"
            inputMode="numeric"
            value={intervalCount}
            onChange={(event) => setIntervalCount(event.target.value)}
            className="h-8"
          />
        </div>
        <div>
          <Label htmlFor="schedule-start" className="text-micro text-ink-2">
            First run
          </Label>
          <Input
            id="schedule-start"
            type="date"
            value={startOn}
            onChange={(event) => setStartOn(event.target.value)}
            className="h-8"
          />
        </div>
        <div>
          <Label htmlFor="schedule-due" className="text-micro text-ink-2">
            Due in days
          </Label>
          <Input
            id="schedule-due"
            inputMode="numeric"
            value={dueInDays}
            onChange={(event) => setDueInDays(event.target.value)}
            className="h-8"
          />
        </div>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-micro font-semibold uppercase tracking-wide text-ink-3">Lines</legend>
        {lines.map((line, index) => (
          <div key={index} className="grid grid-cols-3 gap-2 md:grid-cols-[1fr_4rem_6rem_4rem]">
            <div className="col-span-3 md:col-span-1">
              <Label htmlFor={`recurring-desc-${index}`} className="sr-only">
                Description
              </Label>
              <Input
                id={`recurring-desc-${index}`}
                placeholder="What you are billing for"
                value={line.description}
                onChange={(event) => setLine(index, { description: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`recurring-qty-${index}`} className="sr-only">
                Quantity
              </Label>
              <Input
                id={`recurring-qty-${index}`}
                inputMode="decimal"
                placeholder="Qty"
                value={line.quantity}
                onChange={(event) => setLine(index, { quantity: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`recurring-price-${index}`} className="sr-only">
                Price
              </Label>
              <Input
                id={`recurring-price-${index}`}
                inputMode="decimal"
                placeholder="Price"
                aria-label="Price"
                value={line.unit_price}
                onChange={(event) => setLine(index, { unit_price: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`recurring-tax-${index}`} className="sr-only">
                Tax percent
              </Label>
              <Input
                id={`recurring-tax-${index}`}
                inputMode="decimal"
                placeholder="Tax %"
                aria-label="Tax percent"
                value={line.tax_percent}
                onChange={(event) => setLine(index, { tax_percent: event.target.value })}
                className="h-8"
              />
            </div>
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setLines((current) => [...current, { ...EMPTY_LINE }])}
          >
            Add a line
          </Button>
          <label className="flex items-center gap-2 text-micro text-ink-2">
            <input
              type="checkbox"
              checked={sendEmail}
              onChange={(event) => setSendEmail(event.target.checked)}
            />
            Email the invoice to the customer when it is issued
          </label>
        </div>
      </fieldset>

      {error ? (
        <p role="alert" className="text-micro text-risk">
          {error}
        </p>
      ) : null}

      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={create.isPending}>
          {create.isPending ? 'Saving…' : 'Save schedule'}
        </Button>
      </div>
    </form>
  )
}
