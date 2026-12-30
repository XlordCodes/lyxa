// src/platform-console.test.tsx
/**
 * The console's list.
 *
 * What this guards: the page shows what the console route answered - each
 * workspace with its plan, its seats and when it last did anything - and it says
 * plainly when the account is refused rather than showing an empty list that reads
 * like a deployment with no customers.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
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
          name: 'Northstar Traders',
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

    expect(await screen.findByText('Northstar Traders')).toBeTruthy()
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
})
