// src/platform-console.test.tsx
/**
 * The console's list.
 *
 * What this guards: the page shows what the console route answered - each
 * workspace with its plan, its seats and when it last did anything - and it says
 * plainly when the account is refused rather than showing an empty list that reads
 * like a deployment with no customers.
 *
 * And that closing a business is one request to the route that does it, followed
 * by a fresh read - a button that only changed what was on screen would look
 * identical here and be wrong everywhere.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { PlatformConsole } from '@/pages/PlatformConsole'

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PlatformConsole />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('the platform console', () => {
  it('lists each workspace with its plan, seats and last activity', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 7,
          name: 'Harbour Traders',
          plan: 'growth',
          plan_name: 'Growth',
          seats_people: 3,
          seats_pending: 1,
          seats_included: 10,
          created_at: '2026-12-01T00:00:00Z',
          last_activity: '2026-12-29T09:30:00Z',
        },
      ],
    } as never)

    renderPage()

    expect(await screen.findByText('Harbour Traders')).toBeTruthy()
    expect(screen.getByText('Growth')).toBeTruthy()
    expect(screen.getByText(/3 of 10/)).toBeTruthy()
    expect(screen.getByText(/1 invited/)).toBeTruthy()
    expect(screen.getByText(/Every business you open is written down/)).toBeTruthy()
  })

  it('says an account is refused instead of showing an empty list', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(
      Object.assign(new Error('Forbidden'), {
        response: { data: { detail: 'This is the platform console. Your account does not have access to it.' } },
      }),
    )

    renderPage()

    expect(await screen.findByText(/does not have access to the console/i)).toBeTruthy()
  })

  it('closes a business through the console route and reads the list again', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 7,
          name: 'Harbour Traders',
          plan: 'growth',
          plan_name: 'Growth',
          seats_people: 3,
          seats_pending: 0,
          seats_included: 10,
          created_at: '2026-12-01T00:00:00Z',
          last_activity: '2026-12-29T09:30:00Z',
          suspended_at: null,
          suspended_reason: null,
        },
      ],
    } as never)
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: {} } as never)

    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /close this business/i }))

    await waitFor(() => expect(post).toHaveBeenCalledWith('/platform/workspaces/7/suspend', { reason: null }))
    // One read for the page, one more after the change: the list is reread.
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
  })

  it('shows a closed business as closed, with the way back', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 9,
          name: 'Ironworks Supplies',
          plan: 'starter',
          plan_name: 'Starter',
          seats_people: 1,
          seats_pending: 0,
          seats_included: 2,
          created_at: '2026-12-01T00:00:00Z',
          last_activity: null,
          suspended_at: '2026-12-30T10:00:00Z',
          suspended_reason: 'unpaid invoice',
        },
      ],
    } as never)

    renderPage()

    expect(await screen.findByText(/closed/i)).toBeTruthy()
    expect(screen.getByText(/unpaid invoice/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /reopen/i })).toBeTruthy()
  })
})
