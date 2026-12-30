// src/plan-card-ai-allowance.test.tsx
/**
 * The AI allowance on the plan card.
 *
 * What this guards: the number the screen shows is the number the routes
 * enforce. It used to be the plan's own figure - 50 on Starter, 1,000 on Scale -
 * while every route counted against one deployment setting, so a Scale workspace
 * read 1,000 and was refused at 200. The card now reports the workspace's limit,
 * and no plan carries a figure of its own.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { PlanCard } from '@/components/settings/PlanCard'
import type { Billing } from '@/hooks/useBilling'

function billing(overrides: Record<string, unknown> = {}) {
  return {
    plan: {
      id: 'scale',
      name: 'Scale',
      seats_included: 50,
      blurb: 'For a sales floor.',
      features: ['Audit log and role matrix'],
      current: true,
    },
    seats_used: 1,
    seats_people: 1,
    seats_pending: 0,
    seats_included: 50,
    seats_left: 49,
    plans: [],
    ai_calls_per_day: 200,
    ...overrides,
  } as unknown as Billing
}

function renderCard(payload: Billing) {
  vi.spyOn(api, 'get').mockResolvedValue({ data: payload } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <PlanCard />
    </QueryClientProvider>,
  )
}

const allowance = () =>
  screen.getByText('AI answers a day').nextElementSibling?.textContent?.trim()

describe('the AI allowance on the plan card', () => {
  it('shows the workspace limit, not a figure of the plan own', async () => {
    // A plan payload that still carried its old advertised ceiling must not win.
    const payload = billing({
      plan: {
        id: 'scale',
        name: 'Scale',
        seats_included: 50,
        ai_calls_per_day: 1000,
        blurb: 'For a sales floor.',
        features: ['Audit log and role matrix'],
        current: true,
      },
    })

    renderCard(payload)

    await waitFor(() => expect(allowance()).toBe('200'))
  })

  it('says there is no limit when the deployment sets none', async () => {
    renderCard(billing({ ai_calls_per_day: 0 }))

    await waitFor(() => expect(allowance()).toBe('No limit'))
  })
})
