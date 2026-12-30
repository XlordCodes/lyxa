// src/signup-captcha.test.tsx
/**
 * The question on the signup form.
 *
 * What this guards: a person signing up is shown a challenge and the answer they
 * type travels with the form. Signup was the one route that made a workspace from
 * nothing and needed no session, and nothing stood in front of it. The second
 * test is the retry: a refusal spends the question, so the page asks for a fresh
 * one rather than sending the same answer again.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import api from '@/lib/api'
import { AuthContext } from '@/contexts/auth-context'
import type { User } from '@/contexts/auth-context'
import Register from '@/pages/Register'

const challenges = [
  { id: 'challenge-1', question: 'What is 7 + 4?', expires_in: 300 },
  { id: 'challenge-2', question: 'What is 2 + 3?', expires_in: 300 },
]

function renderPage(register: ReturnType<typeof vi.fn>) {
  let served = 0
  vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
    if (url === '/auth/captcha') {
      const challenge = challenges[Math.min(served, challenges.length - 1)]
      served += 1
      return { data: challenge } as never
    }
    return { data: [] } as never
  })

  const auth = {
    user: null as User | null,
    token: null,
    isAuthenticated: false,
    isLoading: false,
    login: async () => ({ mfaRequired: false }),
    register,
    logout: async () => {},
    loginWithSecondFactor: async () => {},
    updateUser: () => {},
    refreshUser: async () => {},
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={auth as never}>
        <MemoryRouter>
          <Register />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

async function fillTheForm(answer: string) {
  const person = userEvent.setup()
  fireEvent.change(screen.getByLabelText('Full Name'), { target: { value: 'Asha Rao' } })
  fireEvent.change(screen.getByLabelText('Email Address'), { target: { value: 'asha@example.com' } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'SecurePass123!' } })
  // The acceptance box is a Radix checkbox, which answers a real press rather
  // than a synthesised click.
  await person.click(screen.getByRole('checkbox'))
  fireEvent.change(screen.getByLabelText(/What is \d+ \+ \d+\?/), { target: { value: answer } })
}

describe('the signup challenge', () => {
  it('shows the question and sends the answer with the form', async () => {
    const register = vi.fn().mockResolvedValue(undefined)
    renderPage(register)

    expect(await screen.findByLabelText('What is 7 + 4?')).toBeTruthy()

    await fillTheForm('11')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Create account' }))

    await waitFor(() => expect(register).toHaveBeenCalled())
    expect(register.mock.calls[0][4]).toEqual({ id: 'challenge-1', answer: '11' })
  })

  it('asks for a fresh question after a refusal, because the old one is spent', async () => {
    const register = vi.fn().mockRejectedValue(new Error('That answer was not right'))
    renderPage(register)

    expect(await screen.findByLabelText('What is 7 + 4?')).toBeTruthy()

    await fillTheForm('999')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Create account' }))

    // A new challenge is on screen, and the old answer is gone with the old one.
    expect(await screen.findByLabelText('What is 2 + 3?')).toBeTruthy()
    expect((screen.getByLabelText('What is 2 + 3?') as HTMLInputElement).value).toBe('')
  })
})
