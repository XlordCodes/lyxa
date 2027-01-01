// src/lead-round-robin.test.tsx
/**
 * The round-robin switch on the lead capture card.
 *
 * What this guards: the switch reads the workspace's own setting and writes it
 * back through the workspace route, so turning it off is a thing the workspace
 * decided rather than a thing the screen remembered. A toggle that only changed
 * what was on screen would look identical here and be wrong everywhere.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('@/hooks/useAuth', () => ({
  useAuth: () => ({ user: { tenant_id: 42 } }),
}))

import api from '@/lib/api'
import { LeadCaptureCard } from '@/components/settings/LeadCaptureCard'

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <LeadCaptureCard />
    </QueryClientProvider>,
  )
}

describe('the round robin switch', () => {
  it('turns the rotation off through the workspace route', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
      if (path === '/tenants/42') {
        return { data: { page_revisit_alerts: true, round_robin_leads: true } } as never
      }
      return { data: { enabled: true, token: 'tok', snippet: '' } } as never
    })
    const patch = vi.spyOn(api, 'patch').mockResolvedValue({
      data: { round_robin_leads: false },
    } as never)

    renderCard()

    const row = await screen.findByText(/assign new leads round robin/i)
    expect(row).toBeTruthy()
    const button = (await screen.findAllByRole('button', { name: /turn it off/i })).find((b) =>
      b.closest('div')?.textContent?.includes('Assign new leads round robin'),
    )
    expect(button).toBeTruthy()
    fireEvent.click(button as HTMLElement)

    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith('/tenants/42', { round_robin_leads: false }),
    )
  })
})
