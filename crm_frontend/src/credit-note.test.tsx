// src/credit-note.test.tsx
/**
 * The credit-note dialog.
 *
 * What this guards: the dialog has to say what is actually left on the invoice,
 * it has to refuse to submit an empty ask, and when the server refuses an amount
 * that is too large it has to show the sentence the server wrote rather than a
 * status code. The dialog does not decide how much is too much - that rule lives
 * on the server, and a second copy here would be a second answer.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { CreditNoteDialog } from '@/components/finance/CreditNoteDialog'
import type { InvoiceResponse } from '@/types/finance'

const invoice = {
  id: 12,
  tenant_id: 1,
  contact_id: 4,
  total_amount: 3360,
  currency: 'INR',
  status: 'issued',
  invoice_number: 'INV-2026-0042',
  due_date: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: null,
  items: [],
  payments: [],
  amount_paid: 0,
  amount_credited: 400,
  credit_notes: [],
  balance: 2960,
} as unknown as InvoiceResponse

describe('a credit note', () => {
  it('says what is left on the invoice, in the invoice’s currency', () => {
    render(
      <CreditNoteDialog invoice={invoice} pending={false} error={null} onCancel={() => {}} onCredit={() => {}} />,
    )

    const description = screen.getByText(/still owed on INV-2026-0042/)
    expect(description.textContent).toContain('₹2,960.00')
    expect(description.textContent).toContain('keeps its total')
  })

  it('will not submit until there is an amount and a reason', () => {
    const onCredit = vi.fn()
    render(
      <CreditNoteDialog invoice={invoice} pending={false} error={null} onCancel={() => {}} onCredit={onCredit} />,
    )

    const submit = screen.getByRole('button', { name: 'Credit the invoice' }) as HTMLButtonElement
    expect(submit.disabled).toBe(true)

    fireEvent.change(screen.getByLabelText('How much'), { target: { value: '400.00' } })
    expect(submit.disabled).toBe(true)

    fireEvent.change(screen.getByLabelText('Why'), { target: { value: 'One unit returned' } })
    expect(submit.disabled).toBe(false)

    fireEvent.click(submit)
    expect(onCredit).toHaveBeenCalledWith('400.00', 'One unit returned')
  })

  it('shows the refusal the server wrote, not a status code', () => {
    render(
      <CreditNoteDialog
        invoice={invoice}
        pending={false}
        error="Only 2960.00 is left on invoice INV-2026-0042. A credit larger than what is owed would be a refund, and refunds are not in this build."
        onCancel={() => {}}
        onCredit={() => {}}
      />,
    )

    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Only 2960.00 is left')
    expect(alert.textContent).not.toContain('400')
  })
})
