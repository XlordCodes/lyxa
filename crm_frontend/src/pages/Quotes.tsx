import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { StatusPill, type StatusTone } from '@/components/ui/status-pill'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useCompanies } from '@/hooks/useCompanies'
import { useContacts } from '@/hooks/useContacts'
import {
  useConvertQuote,
  useCreateQuote,
  useQuotes,
  useQuote,
  useSetQuoteStatus,
  useUpdateQuote,
  useReviseQuote,
  useAttachQuoteContact,
  useDiscardQuote,
  type Quote,
  type QuoteDetail,
  type QuoteLine,
  type QuoteStatus,
} from '@/hooks/useQuotes'
import { askForPassword } from '@/lib/confirm-password'
import { errorMessage } from '@/lib/pagination'
import { formatMoney } from '@/lib/money'

/**
 * Quotes: a price offered, before it is money owed.
 *
 * The page exists because the alternative today is a draft invoice, and a draft
 * invoice cannot say the two things a quote has to say: it expires, and the
 * customer can decline it. What this screen is for, in the order people use it:
 * write the offer, record what the customer said, and turn an accepted one into
 * the invoice - once.
 */

const TONE: Record<QuoteStatus, StatusTone> = {
  draft: 'neutral',
  sent: 'info',
  accepted: 'positive',
  declined: 'risk',
  expired: 'attention',
}

const LABEL: Record<QuoteStatus, string> = {
  draft: 'Draft',
  sent: 'Sent',
  accepted: 'Accepted',
  declined: 'Declined',
  expired: 'Expired',
}

function formatDay(value: string | null): string {
  // "valid until no expiry" read as a contradiction. A quote with no date is a
  // real state, and it says so in words that do not argue with the sentence
  // they sit in.
  if (!value) return 'no expiry date set'
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function Quotes() {
  const [status, setStatus] = useState<QuoteStatus | ''>('')
  const quotes = useQuotes(status)
  const rows = quotes.data ?? []
  const [openId, setOpenId] = useState<number | null>(null)

  const state = quotes.isLoading ? 'loading' : quotes.isError ? 'error' : rows.length === 0 ? 'empty' : 'ready'

  return (
    <div className="w-full px-4 py-6 lg:px-8">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-title font-semibold text-ink">Quotes</h1>
          <p className="mt-1 text-micro text-ink-3">
            A price you offered, with the date it stops being one. An accepted quote becomes an invoice.
          </p>
        </div>
        <NewQuote />
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Label htmlFor="quote-status" className="text-micro text-ink-2">
          Status
        </Label>
        <select
          id="quote-status"
          value={status}
          onChange={(event) => setStatus(event.target.value as QuoteStatus | '')}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
        >
          <option value="">All</option>
          {(['draft', 'sent', 'accepted', 'declined', 'expired'] as QuoteStatus[]).map((value) => (
            <option key={value} value={value}>
              {LABEL[value]}
            </option>
          ))}
        </select>
      </div>

      <ListState
        status={state}
        noun="quotes"
        error={quotes.error}
        onRetry={() => quotes.refetch()}
        retrying={quotes.isFetching}
        emptyTitle={status ? `No ${LABEL[status].toLowerCase()} quotes` : 'No quotes yet'}
        emptyBody={
          status
            ? 'Nothing is in this state right now. Switch the filter back to All to see everything.'
            : 'A quote is the price you offer before the work. Write one here, and when the customer accepts it, turn it into the invoice.'
        }
      >
        <ul className="divide-y divide-line rounded-sm border border-line bg-panel">
          {rows.map((quote) => (
            <li key={quote.id}>
              <button
                type="button"
                onClick={() => setOpenId(quote.id)}
                className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-left hover:bg-panel-alt"
              >
                <span className="text-body text-ink">{quote.number ?? `Quote ${quote.id}`}</span>
                <StatusPill tone={quote.is_expired ? TONE.expired : TONE[quote.status]}>
                  {quote.is_expired ? 'Expired' : LABEL[quote.status]}
                </StatusPill>
                {quote.invoice_id ? (
                  <span className="text-micro text-ink-3">became invoice #{quote.invoice_id}</span>
                ) : null}
                <span className="text-micro text-ink-3">valid until {formatDay(quote.valid_until)}</span>
                {quote.edited_since_sent ? (
                  // The marker travels with the quote: a list of numbers that
                  // disagree with the copies customers hold is the failure this
                  // is here to prevent.
                  <span className="text-micro text-risk">edited after it was sent</span>
                ) : null}
                <span className="ml-auto text-body text-ink">
                  {formatMoney(quote.total_amount, quote.currency)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </ListState>

      <Sheet open={openId !== null} onOpenChange={(isOpen) => (isOpen ? undefined : setOpenId(null))}>
        <SheetContent className="w-full overflow-y-auto px-4 py-4 sm:max-w-lg">
          {openId !== null ? (
            <QuoteSheet
              quoteId={openId}
              onOpen={(id) => setOpenId(id)}
              onDiscarded={() => {
                setOpenId(null)
                void quotes.refetch()
              }}
            />
          ) : null}
        </SheetContent>
      </Sheet>
    </div>
  )
}

function QuoteSheet({
  quoteId,
  onOpen,
  onDiscarded,
}: {
  quoteId: number
  onOpen: (id: number) => void
  onDiscarded: () => void
}) {
  const detail = useQuote(quoteId)
  const setStatus = useSetQuoteStatus()
  const convert = useConvertQuote()
  const revise = useReviseQuote()
  const attachContact = useAttachQuoteContact()
  const discard = useDiscardQuote()
  // The customer being attached to a quote accepted before the contact rule.
  const contacts = useContacts(1, 50, '')
  const contactOptions = useMemo(() => contacts.data?.items ?? [], [contacts.data])
  const [attachContactId, setAttachContactId] = useState('')
  const [attachError, setAttachError] = useState<string | null>(null)
  const update = useUpdateQuote()
  const [refusal, setRefusal] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)

  const quote: QuoteDetail | undefined = detail.data

  const move = async (next: QuoteStatus) => {
    if (!quote) return
    setRefusal(null)
    try {
      await setStatus.mutateAsync({ id: quote.id, status: next })
      toast.success(next === 'accepted' ? 'Marked accepted.' : `Marked ${LABEL[next].toLowerCase()}.`)
    } catch (caught) {
      // The server's refusal is the sentence worth showing: it names the date
      // the quote expired, or the invoice it already became.
      setRefusal(errorMessage(caught) || 'Could not change that quote.')
    }
  }

  const saveEdit = async (draft: QuoteDraft) => {
    if (!quote) return
    const prepared = linesFromDraft(draft)
    if (!draft.contactId) {
      setEditError('Choose the customer this quote is for.')
      return
    }
    if (prepared.length === 0) {
      setEditError('Add at least one line with a description and a price.')
      return
    }
    setEditError(null)
    try {
      const updated = await update.mutateAsync({
        id: quote.id,
        revision: quote.revision,
        contact_id: draft.contactId ? Number(draft.contactId) : null,
        company_id: draft.companyId ? Number(draft.companyId) : null,
        valid_until: draft.validUntil || null,
        notes: draft.notes.trim() || null,
        items: prepared,
      })
      setEditing(false)
      toast.success(
        updated.edited_since_sent
          ? `Saved as revision ${updated.revision}. Your customer's copy may be out of date.`
          : `Saved as revision ${updated.revision}.`,
      )
    } catch (caught) {
      // A quote somebody else changed, or one already agreed: the server's
      // sentence says which, and both are things this person can act on.
      setEditError(errorMessage(caught) || 'Could not save that change.')
    }
  }

  const makeInvoice = async () => {
    if (!quote) return
    setRefusal(null)
    try {
      const updated = await convert.mutateAsync(quote.id)
      toast.success(`Invoice #${updated.invoice_id} created from ${updated.number ?? 'this quote'}.`)
    } catch (caught) {
      setRefusal(errorMessage(caught) || 'Could not turn that quote into an invoice.')
    }
  }

  return (
    <div className="space-y-4">
      <SheetHeader>
        <SheetTitle>{quote?.number ?? 'This quote'}</SheetTitle>
        <SheetDescription>
          {quote
            ? `${LABEL[quote.status]} · ${
                quote.supersedes_id
                  ? `revision of ${quote.supersedes_number ?? `quote #${quote.supersedes_id}`}`
                  : `revision ${quote.revision}`
              } · valid until ${formatDay(quote.valid_until)}`
            : 'Reading this quote'}
        </SheetDescription>
      </SheetHeader>

      {quote && quote.superseded_by_id ? (
        // The version a customer agreed to, kept readable, and honest about the
        // fact that a newer one exists - so nobody quotes from it by mistake.
        <p role="status" className="rounded-sm border border-line-strong bg-panel-alt px-3 py-2 text-body text-ink-2">
          This quote was superseded by{' '}
          <button
            type="button"
            className="underline hover:text-ink"
            onClick={() => onOpen(quote.superseded_by_id as number)}
          >
            {quote.superseded_by_number ?? `quote #${quote.superseded_by_id}`}
          </button>
          . What is written here is what was agreed at the time.
        </p>
      ) : null}

      {quote && quote.supersedes_id ? (
        <p className="text-micro text-ink-3">
          This is a revision of {quote.supersedes_number ?? `quote #${quote.supersedes_id}`}, which stays as
          it was agreed.
        </p>
      ) : null}

      {quote && quote.status === 'accepted' && !quote.contact_id ? (
        <section
          aria-label="Name the customer"
          className="rounded-sm border border-risk/30 bg-risk-quiet px-3 py-2"
        >
          <p className="text-body text-ink">
            This quote was accepted with nobody on it, so it cannot become an invoice. Name the customer it was
            for - the amounts do not change.
          </p>
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <select
              aria-label="Customer"
              value={attachContactId}
              onChange={(event) => setAttachContactId(event.target.value)}
              className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
            >
              <option value="" disabled>
                Choose the customer
              </option>
              {contactOptions.map((contact) => (
                <option key={contact.id} value={contact.id}>
                  {contact.name}
                </option>
              ))}
            </select>
            <Button
              type="button"
              size="sm"
              onClick={async () => {
                if (!attachContactId) {
                  setAttachError('Choose the customer this quote was for.')
                  return
                }
                setAttachError(null)
                try {
                  await attachContact.mutateAsync({ id: quote.id, contactId: Number(attachContactId) })
                  setAttachContactId('')
                  toast.success('The customer is on the quote now.')
                } catch (caught) {
                  setAttachError(errorMessage(caught) || 'Could not attach that customer.')
                }
              }}
              disabled={attachContact.isPending}
            >
              {attachContact.isPending ? 'Saving…' : 'Attach the customer'}
            </Button>
          </div>
          {attachError ? (
            <p role="alert" className="mt-2 text-body text-risk">
              {attachError}
            </p>
          ) : null}
        </section>
      ) : null}

      {detail.isError ? (
        <p className="text-micro text-ink-2">Could not read this quote. {errorMessage(detail.error)}</p>
      ) : null}

      {quote && editing ? (
        <QuoteForm
          initial={draftFromQuote(quote)}
          submitLabel="Save the change"
          pending={update.isPending}
          error={editError}
          onSubmit={saveEdit}
          onCancel={() => setEditing(false)}
        />
      ) : null}

      {quote && !editing ? (
        <>
          <section aria-label="Lines">
            <h3 className="text-micro font-semibold uppercase tracking-wide text-ink-3">Lines</h3>
            <ul className="mt-1 divide-y divide-line">
              {quote.items.map((line) => (
                <li key={line.id ?? line.description} className="flex flex-wrap items-baseline gap-x-2 py-2">
                  <span className="text-body text-ink">{line.description}</span>
                  <span className="text-micro text-ink-3">
                    {Number(line.quantity)} × {formatMoney(line.unit_price, quote.currency)}
                    {line.tax_rate_bp ? ` · ${line.tax_rate_bp / 100}% tax` : ''}
                  </span>
                  <span className="ml-auto text-body text-ink">
                    {formatMoney(line.taxable_value ?? 0, quote.currency)}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <dl className="space-y-1 border-t border-line pt-2 text-body">
            <div className="flex justify-between">
              <dt className="text-ink-3">Before tax</dt>
              <dd className="text-ink">{formatMoney(quote.subtotal, quote.currency)}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-3">Tax</dt>
              <dd className="text-ink">{formatMoney(quote.tax_total, quote.currency)}</dd>
            </div>
            <div className="flex justify-between font-semibold">
              <dt className="text-ink">Total</dt>
              <dd className="text-ink">{formatMoney(quote.total_amount, quote.currency)}</dd>
            </div>
          </dl>

          {refusal ? (
            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
              {refusal}
            </p>
          ) : null}

          {quote.invoice_id ? (
            <p className="text-body text-ink-2">
              This quote is invoice #{quote.invoice_id}.{' '}
              <Link to="/finance" className="underline hover:text-ink">
                Open Finance
              </Link>
            </p>
          ) : (
            <section aria-label="What happens next" className="flex flex-wrap gap-2">
              {/* A quote edited after it was marked sent: the product says so,
                  and offers the step that clears it once the corrected copy has
                  actually gone out. There is no send route, so "sent" is a
                  person telling the product what they did outside it. */}
              {quote.edited_since_sent ? (
                <p role="status" className="w-full rounded-sm border border-risk/25 bg-risk-quiet px-3 py-2 text-micro text-ink">
                  This quote was edited after it was marked sent, so the copy your customer holds may be out of
                  date. Re-send it, then mark it sent again.
                </p>
              ) : null}
              {quote.status === 'draft' || quote.status === 'sent' ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setEditError(null)
                    setEditing(true)
                  }}
                  disabled={editing}
                >
                  Edit
                </Button>
              ) : null}
              {quote.edited_since_sent && quote.status === 'sent' ? (
                <Button type="button" size="sm" onClick={() => move('sent')} disabled={setStatus.isPending}>
                  {setStatus.isPending ? 'Saving…' : 'Mark sent again'}
                </Button>
              ) : null}
              {quote.status === 'draft' ? (
                <Button type="button" size="sm" onClick={() => move('sent')} disabled={setStatus.isPending}>
                  Mark sent
                </Button>
              ) : null}
              {quote.status === 'draft' || quote.status === 'sent' ? (
                <>
                  <Button type="button" size="sm" onClick={() => move('accepted')} disabled={setStatus.isPending}>
                    Accepted
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => move('declined')}
                    disabled={setStatus.isPending}
                  >
                    Declined
                  </Button>
                </>
              ) : null}
              {quote.status === 'accepted' && !quote.superseded_by_id ? (
                <Button type="button" size="sm" onClick={makeInvoice} disabled={convert.isPending}>
                  {convert.isPending ? 'Creating the invoice…' : 'Make the invoice'}
                </Button>
              ) : null}
              {quote.status === 'accepted' && quote.superseded_by_id ? (
                // A superseded quote is history. Invoicing it would bill the
                // terms that were replaced, and the button sitting next to New
                // revision gives nobody a reason to know that.
                <p className="w-full text-body text-ink-2">
                  This quote was replaced, so it is not invoiced. Invoice{' '}
                  <button
                    type="button"
                    className="underline hover:text-ink"
                    onClick={() => onOpen(quote.superseded_by_id as number)}
                  >
                    {quote.superseded_by_number ?? `quote #${quote.superseded_by_id}`}
                  </button>{' '}
                  instead.
                </p>
              ) : null}
              {quote.status === 'accepted' || quote.status === 'declined' ? (
                // A change to an agreed quote is a new revision, not an edit:
                // this one keeps saying what the customer agreed to.
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={async () => {
                    setRefusal(null)
                    try {
                      const created = await revise.mutateAsync(quote.id)
                      toast.success(`${created.number ?? 'A new revision'} started from ${quote.number ?? 'this quote'}.`)
                    } catch (caught) {
                      setRefusal(errorMessage(caught) || 'Could not start a revision.')
                    }
                  }}
                  disabled={revise.isPending}
                >
                  {revise.isPending ? 'Starting…' : 'New revision'}
                </Button>
              ) : null}
              {quote.status === 'draft' ? (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="text-risk"
                  onClick={async () => {
                    setRefusal(null)
                    const password = await askForPassword(`Discard draft quote ${quote.number ?? `#${quote.id}`}`)
                    if (!password) return
                    try {
                      await discard.mutateAsync({ id: quote.id, password })
                      toast.success('The draft is gone.')
                      onDiscarded()
                    } catch (caught) {
                      setRefusal(errorMessage(caught) || 'Could not discard that draft.')
                    }
                  }}
                  disabled={discard.isPending}
                >
                  Discard draft
                </Button>
              ) : null}
            </section>
          )}
          {quote.status === 'accepted' && !quote.invoice_id ? (
            <p className="text-micro text-ink-3">
              The invoice takes this quote's lines and its own serial, so the two documents cannot disagree about the
              amount.
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  )
}

type DraftLine = { description: string; quantity: string; unit_price: string; tax_percent: string }

// Empty, not "1": the placeholder is the only label these three boxes have at
// narrow widths, and a pre-filled 1 hides the word "Qty" behind a number that
// reads as if somebody had typed it. An empty quantity saves as 1.
const EMPTY_LINE: DraftLine = { description: '', quantity: '', unit_price: '', tax_percent: '' }

type QuoteDraft = {
  contactId: string
  companyId: string
  validUntil: string
  notes: string
  lines: DraftLine[]
}

/** A quote's own fields, filled in from nothing or from a quote being corrected. */
function QuoteForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: {
  initial: QuoteDraft
  submitLabel: string
  pending: boolean
  error: string | null
  onSubmit: (draft: QuoteDraft) => void
  onCancel: () => void
}) {
  const companies = useCompanies()
  const contacts = useContacts(1, 50, '')
  const [contactId, setContactId] = useState(initial.contactId)
  const [companyId, setCompanyId] = useState(initial.companyId)
  const [validUntil, setValidUntil] = useState(initial.validUntil)
  const [notes, setNotes] = useState(initial.notes)
  const [lines, setLines] = useState<DraftLine[]>(initial.lines)

  const contactOptions = useMemo(() => contacts.data?.items ?? [], [contacts.data])

  const setLine = (index: number, patch: Partial<DraftLine>) => {
    setLines((current) => current.map((line, i) => (i === index ? { ...line, ...patch } : line)))
  }

  return (
    <form
      className="w-full max-w-xl space-y-3 rounded-sm border border-line bg-panel p-3"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit({ contactId, companyId, validUntil, notes, lines })
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="quote-contact" className="text-micro text-ink-2">
            Contact
          </Label>
          <select
            id="quote-contact"
            value={contactId}
            onChange={(event) => setContactId(event.target.value)}
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="" disabled>
              Choose the customer
            </option>
            {contactOptions.map((contact) => (
              <option key={contact.id} value={contact.id}>
                {contact.name}
              </option>
            ))}
          </select>
          <p className="mt-1 text-micro text-ink-3">
            Required: a quote is an offer to somebody, and a quote with nobody on it can never become an
            invoice.
          </p>
        </div>
        <div>
          <Label htmlFor="quote-company" className="text-micro text-ink-2">
            Company (optional)
          </Label>
          <select
            id="quote-company"
            value={companyId}
            onChange={(event) => setCompanyId(event.target.value)}
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">No company</option>
            {(companies.data ?? []).map((company) => (
              <option key={company.id} value={company.id}>
                {company.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="quote-valid-until" className="text-micro text-ink-2">
            Valid until
          </Label>
          <Input
            id="quote-valid-until"
            type="date"
            value={validUntil}
            onChange={(event) => setValidUntil(event.target.value)}
            className="h-8"
          />
        </div>
        <div>
          <Label htmlFor="quote-notes" className="text-micro text-ink-2">
            Notes (optional)
          </Label>
          <Input id="quote-notes" value={notes} onChange={(event) => setNotes(event.target.value)} className="h-8" />
        </div>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-micro font-semibold uppercase tracking-wide text-ink-3">Lines</legend>
        {lines.map((line, index) => (
          // The description is the field people type most into, so it keeps a
          // row of its own until there is width for four columns. At 640 the
          // sidebar leaves 408px, and four columns there gave the description
          // 78px - the most-used field as the narrowest one.
          <div key={index} className="grid grid-cols-3 gap-2 md:grid-cols-[1fr_4rem_6rem_4rem]">
            <div className="col-span-3 md:col-span-1">
              <Label htmlFor={`line-desc-${index}`} className="sr-only">
                Description
              </Label>
              <Input
                id={`line-desc-${index}`}
                placeholder="What you are quoting for"
                value={line.description}
                onChange={(event) => setLine(index, { description: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`line-qty-${index}`} className="sr-only">
                Quantity
              </Label>
              <Input
                id={`line-qty-${index}`}
                inputMode="decimal"
                placeholder="Qty"
                value={line.quantity}
                onChange={(event) => setLine(index, { quantity: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`line-price-${index}`} className="sr-only">
                Price
              </Label>
              <Input
                id={`line-price-${index}`}
                inputMode="decimal"
                placeholder="Price"
                aria-label="Price"
                value={line.unit_price}
                onChange={(event) => setLine(index, { unit_price: event.target.value })}
                className="h-8"
              />
            </div>
            <div>
              <Label htmlFor={`line-tax-${index}`} className="sr-only">
                Tax percent
              </Label>
              <Input
                id={`line-tax-${index}`}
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
        <div className="flex items-center justify-between gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setLines((current) => [...current, { ...EMPTY_LINE }])}
          >
            Add a line
          </Button>
          {/* No total here on purpose: tax is worked out by the server, and a
              number on this form that disagreed with the saved quote would be
              the one thing a customer would remember. */}
          <p className="text-micro text-ink-3">The total, with tax, is worked out when the quote is saved.</p>
        </div>
      </fieldset>

      {error ? (
        <p role="alert" className="text-micro text-risk">
          {error}
        </p>
      ) : null}

      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
      </div>
    </form>
  )
}

/** The lines and prices a saved quote carries, as the form holds them. */
function draftFromQuote(quote: QuoteDetail): QuoteDraft {
  return {
    contactId: quote.contact_id ? String(quote.contact_id) : '',
    companyId: quote.company_id ? String(quote.company_id) : '',
    validUntil: quote.valid_until ?? '',
    notes: quote.notes ?? '',
    lines:
      quote.items.length > 0
        ? quote.items.map((line) => ({
            description: line.description,
            quantity: String(line.quantity),
            unit_price: String(line.unit_price),
            tax_percent: line.tax_rate_bp ? String(line.tax_rate_bp / 100) : '',
          }))
        : [{ ...EMPTY_LINE }],
  }
}

function linesFromDraft(draft: QuoteDraft): QuoteLine[] {
  return draft.lines
    .filter((line) => line.description.trim() !== '' && line.unit_price.trim() !== '')
    .map((line) => ({
      description: line.description.trim(),
      quantity: line.quantity.trim() || '1',
      unit_price: line.unit_price.trim(),
      tax_rate_bp: Math.round(Number(line.tax_percent || '0') * 100),
    }))
}

function NewQuote() {
  const create = useCreateQuote()
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (draft: QuoteDraft) => {
    const prepared = linesFromDraft(draft)
    if (!draft.contactId) {
      setError('Choose the customer this quote is for.')
      return
    }
    if (prepared.length === 0) {
      setError('Add at least one line with a description and a price.')
      return
    }
    try {
      const created = await create.mutateAsync({
        contact_id: draft.contactId ? Number(draft.contactId) : null,
        company_id: draft.companyId ? Number(draft.companyId) : null,
        valid_until: draft.validUntil || null,
        notes: draft.notes.trim() || null,
        items: prepared,
      })
      toast.success(`${created.number ?? 'Quote'} saved.`)
      setError(null)
      setOpen(false)
    } catch (caught) {
      setError(errorMessage(caught) || 'Could not save that quote.')
    }
  }

  if (!open) {
    return (
      <Button type="button" size="sm" onClick={() => setOpen(true)}>
        New quote
      </Button>
    )
  }

  return (
    <QuoteForm
      initial={{ contactId: '', companyId: '', validUntil: '', notes: '', lines: [{ ...EMPTY_LINE }] }}
      submitLabel="Save quote"
      pending={create.isPending}
      error={error}
      onSubmit={submit}
      onCancel={() => setOpen(false)}
    />
  )
}

export type { Quote }
