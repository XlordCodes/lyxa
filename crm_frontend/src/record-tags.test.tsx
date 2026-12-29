/**
 * The tags on a contact or a deal.
 *
 * What this guards: the labels have routes, and a route nobody can reach from a
 * screen is a feature that exists only in the API. Three things have to work - the
 * chips show what the record carries, adding one posts the name to the record it
 * belongs to, and removing one takes that label off that record and no other.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { RecordTags } from '@/components/tags/RecordTags';
import { renderScreen } from '@/test/render-screen';

describe('the tags on a record', () => {
  it('shows what the record carries and posts a new one to it', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/contacts/7/tags') {
        return { data: [{ id: 3, name: 'trade fair' }] } as never;
      }
      return { data: [{ id: 3, name: 'trade fair', count: 4 }] } as never;
    });
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 9, name: 'regular' } } as never);

    renderScreen(<RecordTags entity="contact" recordId={7} />, '/contacts');

    expect(await screen.findByText('trade fair')).toBeTruthy();

    const input = screen.getByLabelText('Add a tag');
    fireEvent.change(input, { target: { value: 'regular' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/contacts/7/tags');
    expect(post.mock.calls[0][1]).toEqual({ name: 'regular' });
    expect(get).toHaveBeenCalledWith('/contacts/7/tags');
  });

  it('takes a label off the record it was removed from', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/deals/12/tags') {
        return { data: [{ id: 5, name: 'renewal' }] } as never;
      }
      return { data: [] } as never;
    });
    const remove = vi.spyOn(api, 'delete').mockResolvedValue({ data: null } as never);

    renderScreen(<RecordTags entity="deal" recordId={12} />, '/deals');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove the tag renewal' }));

    await waitFor(() => expect(remove).toHaveBeenCalled());
    expect(remove.mock.calls[0][0]).toBe('/deals/12/tags/5');
  });

  it('says so when there are none, rather than showing an empty space', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never);

    renderScreen(<RecordTags entity="contact" recordId={3} />, '/contacts');

    expect(await screen.findByText(/No tags yet/)).toBeTruthy();
  });
});
