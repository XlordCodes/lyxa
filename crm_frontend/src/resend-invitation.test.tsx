/**
 * An invitation that was lost can be sent again from the team screen.
 *
 * What this guards: the resend route needed an invite id and nothing in the
 * product listed an invitation, so the one action that fixes a filtered email
 * had no way in. The list has to show what is open, and the button has to call
 * the route with the id of the row it belongs to.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { PendingInvites } from '@/components/settings/PendingInvites';
import { renderScreen } from '@/test/render-screen';

describe('resending an invitation', () => {
  it('lists the open invitation and posts to its own id', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        {
          id: 12,
          email: 'lost@example.com',
          role_name: 'member',
          expires_at: '2026-12-20T10:00:00+05:30',
          created_at: '2026-12-18T10:00:00+05:30',
        },
      ],
    } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: {} } as never);

    renderScreen(<PendingInvites />, '/settings');

    expect(await screen.findByText(/lost@example.com/)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Resend' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/auth/users/invite/12/resend');
  });
});
