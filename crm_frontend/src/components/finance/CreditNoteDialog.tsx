// src/components/finance/CreditNoteDialog.tsx
/**
 * Take money off an invoice.
 *
 * Voiding erases a whole charge; a payment reduces the balance by saying money
 * arrived. A credit note says "400 less, because the customer returned one of
 * them", which is the thing neither of the other two can say.
 *
 * Two rules live on the server and not here: how much is still owed, and whether
 * an amount is too large. The dialog says what the balance is, and if somebody
 * asks for more than that it shows the refusal the server sent rather than
 * deciding for itself - a second copy of a money rule is a second answer.
 */
import { useState } from 'react'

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
import type { InvoiceResponse } from '@/types/finance'

interface CreditNoteDialogProps {
  invoice: InvoiceResponse | null
  pending: boolean
  error: string | null
  onCancel: () => void
  onCredit: (amount: string, reason: string) => void
}

export function CreditNoteDialog({ invoice, pending, error, onCancel, onCredit }: CreditNoteDialogProps) {
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')

  const balance = Number(invoice?.balance ?? 0)
  const code = invoice?.currency

  return (
    <Dialog open={!!invoice} onOpenChange={(open) => (open ? null : onCancel())}>
      <DialogContent className="sm:max-w-[420px]">
        <DialogHeader>
          <DialogTitle>Credit note</DialogTitle>
          <DialogDescription>
            {invoice
              ? `${formatMoney(balance, code)} is still owed on ${
                  invoice.invoice_number ?? `#${invoice.id}`
                }. The invoice keeps its total; this takes the amount off what is owed.`
              : null}
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            onCredit(amount.trim(), reason.trim())
          }}
        >
          <div className="space-y-3 py-4">
            <div className="space-y-2">
              <Label htmlFor="credit-amount">How much</Label>
              <Input
                id="credit-amount"
                inputMode="decimal"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                placeholder="400.00"
                className="h-9"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="credit-reason">Why</Label>
              <Input
                id="credit-reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="One unit returned, price correction, goodwill"
                className="h-9"
                maxLength={200}
              />
              <p className="text-micro text-ink-3">
                Written on the note and kept in the invoice's money history.
              </p>
            </div>
            {error ? (
              <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                {error}
              </p>
            ) : null}
          </div>
          <DialogFooter className="gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              Cancel
            </Button>
            <Button type="submit" disabled={pending || !amount.trim() || reason.trim().length < 3}>
              {pending ? 'Crediting...' : 'Credit the invoice'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
