// src/sales-target.test.tsx
/**
 * The sales target card.
 *
 * What this guards: the card has to say the target and what has been won against
 * it, it must not do that arithmetic itself, and it must not hide the won deals
 * that carry no closing date - "we hit the number" is a different sentence when
 * rows are missing from the count.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { SalesTargetCard } from '@/components/finance/SalesTargetCard'

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <SalesTargetCard />
    </QueryClientProvider>,
  )
}

const thisMonth = () => {
  const today = new Date()
  const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1))
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0))
  return { start: start.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) }
}

describe('a sales target', () => {
  it('shows what was won against the target the server worked out', async () => {
    const { start, end } = thisMonth()
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 1,
          owner_id: null,
          period_start: start,
          period_end: end,
          currency: 'INR',
          amount_cents: 1000000,
          achieved_cents: 250000,
          remaining_cents: 750000,
          percent: 25,
          won_deals_without_a_date: 0,
        },
      ],
    } as never)

    renderCard()

    expect(await screen.findByText(/₹2,500\.00/)).toBeTruthy()
    expect(screen.getByText(/of ₹10,000\.00 · 25%/)).toBeTruthy()
    expect(screen.getByText(/₹7,500\.00 still to sell/)).toBeTruthy()
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('25')
  })

  it('says how many won deals count in no period', async () => {
    const { start, end } = thisMonth()
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 1,
          owner_id: null,
          period_start: start,
          period_end: end,
          currency: 'INR',
          amount_cents: 1000000,
          achieved_cents: 0,
          remaining_cents: 1000000,
          percent: 0,
          won_deals_without_a_date: 2,
        },
      ],
    } as never)

    renderCard()

    expect(await screen.findByText(/2 won deals have no closing date/)).toBeTruthy()
  })

  it('sets a target for the current month, in cents', async () => {
    const { start, end } = thisMonth()
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never)
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 2 } } as never)

    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'Set a target' }))
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '500000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save target' }))

    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe('/sales/targets')
    expect(post.mock.calls[0][1]).toEqual({
      period_start: start,
      period_end: end,
      amount_cents: 50000000,
    })
  })
})
