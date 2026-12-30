// src/platform-support.test.tsx
/**
 * The support view.
 *
 * What this guards: the reason is required before anything opens, the window that
 * opened is the one that is read, and a window that is over says so instead of
 * showing a business somebody thinks they still have open.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { PlatformSupport } from '@/pages/PlatformSupport'

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/platform/businesses/7']}>
        <Routes>
          <Route path="/platform/businesses/:id" element={<PlatformSupport />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const VIEW = {
  id: 7,
  name: 'Harbour Traders',
  plan_name: 'Growth',
  currency: 'INR',
  suspended_at: null,
  suspended_reason: null,
  last_activity: '2026-12-29T09:30:00Z',
  people: [{ id: 1, name: 'Asha', email: 'asha@harbour.test', role: 'admin' }],
  counts: { contacts: 12, deals: 3 },
}

describe('the support view', () => {
  it('will not open without a reason, then shows the business once it has one', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue({
      data: { session_id: 4, reason: 'customer says invoices are missing', expires_at: '2026-12-31T04:00:00Z' },
    } as never)
    vi.spyOn(api, 'get').mockResolvedValue({ data: VIEW } as never)

    renderPage()

    const button = screen.getByRole('button', { name: /open the view/i }) as HTMLButtonElement
    expect(button.disabled).toBe(true)

    fireEvent.change(screen.getByLabelText(/why are you opening this/i), {
      target: { value: 'customer says invoices are missing' },
    })
    fireEvent.click(button)

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/platform/workspaces/7/support', {
        reason: 'customer says invoices are missing',
      }),
    )
    expect(await screen.findByText('Harbour Traders')).toBeTruthy()
    expect(screen.getByText('asha@harbour.test')).toBeTruthy()
    expect(screen.getByText(/closes by itself at/i)).toBeTruthy()
  })

  it('says the window is closed instead of showing the business', async () => {
    vi.spyOn(api, 'post').mockResolvedValue({
      data: { session_id: 4, reason: 'checking', expires_at: '2026-12-31T04:00:00Z' },
    } as never)
    vi.spyOn(api, 'get').mockRejectedValue(
      Object.assign(new Error('Forbidden'), {
        response: { data: { detail: 'This support view is closed. Open it again to look at the business.' } },
      }),
    )

    renderPage()

    fireEvent.change(screen.getByLabelText(/why are you opening this/i), {
      target: { value: 'checking' },
    })
    fireEvent.click(screen.getByRole('button', { name: /open the view/i }))

    expect(await screen.findByText(/this support view is closed/i)).toBeTruthy()
  })
})
