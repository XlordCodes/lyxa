// src/report-builder.test.tsx
/**
 * The report builder card.
 *
 * What this guards: the columns on offer come from the server's registry, a
 * report saves the columns and grouping that were picked, and running one shows
 * the rows. The registry is the safety story - a column the API does not declare
 * cannot be picked here - so the first test is that the screen is built from it.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { ReportBuilderCard } from '@/components/reports/ReportBuilderCard'

const datasets = [
  {
    key: 'deals',
    label: 'Deals',
    columns: [
      { key: 'value_cents', label: 'Value', kind: 'currency', ops: ['between'] },
      { key: 'seller_id', label: 'Seller', kind: 'number', ops: ['eq', 'in'] },
    ],
  },
]

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ReportBuilderCard />
    </QueryClientProvider>,
  )
}

describe('the report builder', () => {
  it('offers only the columns the server declares', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/reports/datasets') return { data: datasets } as never
      return { data: [] } as never
    })

    renderCard()

    expect(await screen.findByLabelText('Value')).toBeTruthy()
    expect(screen.getByLabelText('Seller')).toBeTruthy()
    expect(screen.queryByLabelText('tenant_id')).toBeNull()
  })

  it('saves the columns and the grouping that were picked', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/reports/datasets') return { data: datasets } as never
      return { data: [] } as never
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 5 } } as never)

    renderCard()

    fireEvent.change(await screen.findByLabelText('Report name'), {
      target: { value: 'Deals by seller' },
    })
    fireEvent.click(screen.getByLabelText('Value'))
    fireEvent.click(screen.getByLabelText('Seller'))
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'seller_id' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save report' }))

    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe('/reports')
    expect(post.mock.calls[0][1]).toEqual({
      name: 'Deals by seller',
      dataset: 'deals',
      columns: ['value_cents', 'seller_id'],
      filters: [],
      group_by: ['seller_id'],
    })
  })

  it('runs a saved report and shows its rows', async () => {
    // Running a report is a read: the rows come from a GET, so a viewer can run
    // the same report the matrix lets them read.
    const get = vi.spyOn(api, 'get')
    get.mockImplementation(async (url: string) => {
      if (url === '/reports/datasets') return { data: datasets } as never
      if (url === '/reports')
        return {
          data: [{ id: 9, name: 'Deals by seller', dataset: 'deals', columns: ['value_cents'], group_by: [] }],
        } as never
      if (url === '/reports/9/rows') {
        return { data: { header: ['value_cents'], rows: [['123400']], truncated: false } } as never
      }
      return { data: [] } as never
    })

    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'Run' }))

    await waitFor(() => expect(screen.getByText('123400')).toBeTruthy())
    expect(screen.getByText('value_cents')).toBeTruthy()
    expect(get.mock.calls.map((call) => call[0])).toContain('/reports/9/rows')
  })
})
