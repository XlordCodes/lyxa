/**
 * Acting on a selection of customers.
 *
 * What this guards: the three bulk routes exist, and a route nobody can reach from
 * a screen is a feature that lives only in the API. The bar has to carry the ids
 * the person ticked, and the delete has to ask for the password the server wants -
 * a bulk delete that failed the confirm would be a button that always errors.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { ContactsBulkBar } from '@/components/contacts/ContactsBulkBar';
import { renderScreen } from '@/test/render-screen';

vi.mock('@/lib/confirm-password', async () => {
  const actual = await vi.importActual<typeof import('@/lib/confirm-password')>(
    '@/lib/confirm-password',
  );
  return { ...actual, askForPassword: vi.fn(async () => 'the-password') };
});

import { askForPassword } from '@/lib/confirm-password';

describe('a selection of customers', () => {
  it('says how many are selected and assigns them to you', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { affected: 3 } } as never);
    const done = vi.fn();

    renderScreen(<ContactsBulkBar contactIds={[1, 2, 3]} userId={9} onDone={done} />, '/contacts');

    expect(await screen.findByText('3 customers selected')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Assign to me' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/contacts/bulk-assign');
    expect(post.mock.calls[0][1]).toEqual({ contact_ids: [1, 2, 3], owner_id: 9 });
    expect(done).toHaveBeenCalled();
  });

  it('tags the whole selection with one name', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: [{ id: 1, name: 'regular', count: 2 }] } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { affected: 2 } } as never);

    renderScreen(<ContactsBulkBar contactIds={[4, 5]} userId={9} onDone={vi.fn()} />, '/contacts');

    fireEvent.click(await screen.findByRole('button', { name: 'Add a tag' }));
    fireEvent.change(screen.getByLabelText('Tag'), { target: { value: 'trade fair' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add the tag' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/contacts/bulk-tag');
    expect(post.mock.calls[0][1]).toEqual({ contact_ids: [4, 5], name: 'trade fair' });
  });

  it('deletes the selection with the password the route asks for', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { affected: 1 } } as never);

    renderScreen(<ContactsBulkBar contactIds={[7]} userId={9} onDone={vi.fn()} />, '/contacts');

    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(askForPassword).toHaveBeenCalledWith('Delete 1 customer');
    expect(post.mock.calls[0][0]).toBe('/contacts/bulk-delete');
    expect(post.mock.calls[0][1]).toEqual({ contact_ids: [7] });
    expect(post.mock.calls[0][2]).toEqual({ headers: { 'X-Confirm-Password': 'the-password' } });
  });

  it('does nothing when the password prompt is cancelled', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never);
    const post = vi.spyOn(api, 'post');
    (askForPassword as unknown as { mockResolvedValueOnce: (v: null) => void }).mockResolvedValueOnce(
      null,
    );

    renderScreen(<ContactsBulkBar contactIds={[8]} userId={9} onDone={vi.fn()} />, '/contacts');

    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));

    await waitFor(() => expect(askForPassword).toHaveBeenCalled());
    expect(post).not.toHaveBeenCalled();
  });
});
