// src/gst-summary.test.tsx
/**
 * The GST summary on the Finance page.
 *
 * What this guards: output tax for a period is on a screen at all. The route has
 * answered since invoice lines carried a rate, and nothing showed it, so the
 * numbers a return is filled from were reachable only with a hand-written query.
 * The second test is the honest empty state: a period with no invoices says so
 * rather than showing a table of zeros, which reads like a period whose tax came
 * to nothing.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { GstSummaryCard } from '@/components/finance/GstSummaryCard'

const summary = {
  from_date: '2026-12-01T00:00:00Z',
  to_date: '2027-01-01T00:00:00Z',
  invoice_count: 2,
  taxable_value: '10000.00',
  cgst: '900.00',
  sgst: '900.00',
  igst: '0.00',
  tax_total: '1800.00',
  by_rate: [
    { tax_rate_bp: 1800, taxable_value: '10000.00', cgst: '900.00', sgst: '900.00', igst: '0.00', tax: '1800.00' },
  ],
}

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <GstSummaryCard />
    </QueryClientProvider>,
  )
}

describe('the GST summary', () => {
  it('shows the period totals and the split by rate', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: summary } as never)

    renderCard()

    expect(await screen.findByRole('heading', { name: 'GST summary' })).toBeTruthy()
    await waitFor(() => expect(screen.getByText('18%')).toBeTruthy())
    // The totals block and the per-rate row both carry these, which is the point:
    // one period, one set of figures, shown twice for two readings.
    expect(screen.getAllByText(/10,000/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/1,800/).length).toBeGreaterThan(0)
    expect(screen.getByText('2 invoices')).toBeTruthy()
  })

  it('does not take the invoice table down when the body is not a summary', async () => {
    // The card sits above the invoice table. An answer it did not expect - a
    // list where a summary was asked for - must leave the page standing rather
    // than throwing on a missing field and blanking everything below it.
    vi.spyOn(api, 'get').mockResolvedValue({ data: [{ id: 1 }] } as never)

    renderCard()

    expect(await screen.findByRole('heading', { name: 'GST summary' })).toBeTruthy()
    expect(screen.queryByText('18%')).toBeNull()
  })

  it('says a period held no invoices instead of showing zeros', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: { ...summary, invoice_count: 0, taxable_value: '0', cgst: '0', sgst: '0', igst: '0', tax_total: '0', by_rate: [] },
    } as never)

    renderCard()

    expect(
      await screen.findByText(/No invoice was issued in this period/i),
    ).toBeTruthy()
    expect(screen.queryByText('18%')).toBeNull()
  })
})
