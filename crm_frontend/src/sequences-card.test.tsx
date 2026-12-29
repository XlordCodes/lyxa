// src/sequences-card.test.tsx
/**
 * The sequences card.
 *
 * What this guards: a sequence is more than one step with waits, and the runs
 * list has to say why each one ended - replied, paid, switched off. The screen is
 * where "the drip kept sending after they answered" would become visible, so the
 * reason on the row is the thing worth testing.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { SequencesCard } from '@/components/settings/SequencesCard'

const sequence = {
  id: 4,
  name: 'Three follow-ups',
  trigger: 'lead.created',
  enabled: true,
  steps: [
    { position: 1, wait_minutes: 0, action: 'create_task', channel: null, template_id: null, task_title: 'Call them' },
    {
      position: 2,
      wait_minutes: 120,
      action: 'send_template',
      channel: 'email',
      template_id: 9,
      task_title: null,
    },
  ],
}

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <SequencesCard />
    </QueryClientProvider>,
  )
}

describe('sequences', () => {
  it('shows the steps in order, with the wait each one has', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/sequences') return { data: [sequence] } as never
      return { data: [] } as never
    })

    renderCard()

    expect(await screen.findByText('Three follow-ups')).toBeTruthy()
    expect(screen.getByText(/straight away: create the task "Call them"/)).toBeTruthy()
    expect(screen.getByText(/after 2 hours: send a template by email/)).toBeTruthy()
  })

  it('says why a run stopped', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/sequences') return { data: [sequence] } as never
      if (url === '/sequences/4/runs')
        return {
          data: [
            {
              id: 1,
              step_position: 2,
              subject_type: 'lead',
              subject_id: 7,
              due_at: '2026-12-29T10:00:00Z',
              state: 'stopped',
              reason: 'The customer replied, so the sequence stopped.',
            },
          ],
        } as never
      return { data: [] } as never
    })

    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'Runs' }))

    await waitFor(() =>
      expect(screen.getByText(/The customer replied, so the sequence stopped\./)).toBeTruthy(),
    )
  })

  it('saves a new sequence off, with its steps', async () => {
    vi.spyOn(api, 'get').mockImplementation(async () => ({ data: [] }) as never)
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 11 } } as never)
    const put = vi.spyOn(api, 'put').mockResolvedValue({ data: { id: 11 } } as never)

    renderCard()

    fireEvent.change(await screen.findByLabelText('New sequence'), {
      target: { value: 'Two touches' },
    })
    fireEvent.change(screen.getByLabelText('Task title for step 1'), {
      target: { value: 'Send the deck' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save sequence' }))

    await waitFor(() => expect(put).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe('/sequences')
    expect(put.mock.calls[0][0]).toBe('/sequences/11/steps')
    expect(put.mock.calls[0][1]).toEqual({
      steps: [
        {
          wait_minutes: 0,
          action: 'create_task',
          channel: null,
          template_id: null,
          task_title: 'Send the deck',
        },
      ],
    })
  })
})
