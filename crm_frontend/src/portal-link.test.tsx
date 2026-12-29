// src/portal-link.test.tsx
/**
 * The portal link button.
 *
 * What this guards: a member has to be able to reach the customer's page from a
 * screen, because a link nobody can find is a feature that exists only in the
 * API. Copying asks the API for the link; cancelling calls the revoke route and
 * hands back the replacement, which is the whole point of cancelling.
 */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import api from '@/lib/api'
import { PortalLinkButton } from '@/components/contacts/PortalLinkButton'

function renderButton() {
  return render(<PortalLinkButton contactId={7} />)
}

describe('the customer portal link', () => {
  it('asks the API for the link and puts it on the clipboard', async () => {
    const get = vi
      .spyOn(api, 'get')
      .mockResolvedValue({ data: { url: 'https://lyxa.example/v1/api/portal/abc' } } as never)
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })

    renderButton()
    fireEvent.click(screen.getByRole('button', { name: /Copy portal link/i }))

    await waitFor(() => expect(get).toHaveBeenCalledWith('/contacts/7/portal-link'))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('https://lyxa.example/v1/api/portal/abc'))
  })

  it('cancels the old link and copies the new one', async () => {
    const post = vi
      .spyOn(api, 'post')
      .mockResolvedValue({ data: { url: 'https://lyxa.example/v1/api/portal/new' } } as never)
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })

    renderButton()
    fireEvent.click(screen.getByRole('button', { name: /Cancel old link/i }))

    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][0]).toBe('/contacts/7/portal-link/revoke')
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('https://lyxa.example/v1/api/portal/new'))
  })

  it('shows the server’s sentence when it refuses', async () => {
    vi.spyOn(api, 'get').mockRejectedValue({
      response: { data: { error: { message: 'No such customer in this workspace.' } } },
    } as never)

    renderButton()
    fireEvent.click(screen.getByRole('button', { name: /Copy portal link/i }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('No such customer in this workspace.')
  })
})
