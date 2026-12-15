/**
 * The page that answers "what do I have to do today".
 *
 * Grouping is the point: an overdue task has to be visible as overdue rather than
 * sorted by when it was written. And the page has to be a page - a route and a
 * link in the navigation - or it is a component nobody opens.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import api from '@/lib/api';
import { Tasks } from '@/pages/Tasks';
import { renderScreen } from '@/test/render-screen';

describe('the tasks page', () => {
  it('groups by when it is due, with the overdue work first', async () => {
    renderScreen(<Tasks />, '/tasks');

    const overdue = await screen.findByRole('region', { name: 'Overdue' });
    expect(within(overdue).getByText('Send the GST invoice copy')).toBeInTheDocument();

    const today = screen.getByRole('region', { name: 'Today' });
    expect(within(today).getByText('Call about the ledger order')).toBeInTheDocument();

    const undated = screen.getByRole('region', { name: 'No date' });
    expect(within(undated).getByText('Ask about the renewal')).toBeInTheDocument();
  });

  it('links a task to the record it is about', async () => {
    renderScreen(<Tasks />, '/tasks');
    const today = await screen.findByRole('region', { name: 'Today' });
    const link = within(today).getByRole('link', { name: 'Deal' });
    expect(link).toHaveAttribute('href', '/deals?deal=9');
  });

  it('closing a task from the page calls the complete route for that task', async () => {
    const post = vi.spyOn(api, 'post');
    renderScreen(<Tasks />, '/tasks');

    const overdue = await screen.findByRole('region', { name: 'Overdue' });
    fireEvent.click(within(overdue).getByRole('button', { name: /^Mark done: / }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls.some(([url]) => url === '/tasks/1/complete')).toBe(true);
  });

  it('offers the done and all views rather than only the open one', async () => {
    renderScreen(<Tasks />, '/tasks');
    expect(await screen.findByRole('tab', { name: 'Open' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'Done' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'All' })).toBeInTheDocument();
  });

  it('moves a task to another day from the page', async () => {
    const patch = vi.spyOn(api, 'patch')
    renderScreen(<Tasks />, '/tasks');

    const overdue = await screen.findByRole('region', { name: 'Overdue' });
    fireEvent.click(within(overdue).getByRole('button', { name: /^Reschedule: / }));
    fireEvent.change(screen.getByLabelText(/Move .* to/i), {
      target: { value: '2026-12-20T09:30' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save date' }));

    await waitFor(() => expect(patch).toHaveBeenCalled());
    const call = patch.mock.calls.find(([url]) => url === '/tasks/1');
    if (!call) throw new Error(`no reschedule was sent: ${patch.mock.calls.map(([u]) => u).join(', ')}`);
    const body = call[1] as { due_at: string };
    // The input is local wall-clock; the API takes an instant.
    expect(new Date(body.due_at).getTime()).toBe(new Date('2026-12-20T09:30').getTime());
  });

  it('takes the date off a task instead of forcing a new one', async () => {
    const patch = vi.spyOn(api, 'patch')
    renderScreen(<Tasks />, '/tasks');

    const overdue = await screen.findByRole('region', { name: 'Overdue' });
    fireEvent.click(within(overdue).getByRole('button', { name: /^Reschedule: / }));
    fireEvent.click(screen.getByRole('button', { name: 'No date' }));

    await waitFor(() => expect(patch).toHaveBeenCalled());
    const call = patch.mock.calls.find(([url]) => url === '/tasks/1');
    expect((call?.[1] as { due_at: unknown }).due_at).toBeNull();
  });
});
