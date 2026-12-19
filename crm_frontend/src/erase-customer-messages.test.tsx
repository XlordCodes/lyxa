/**
 * Erasing a customer's messages from their own screen.
 *
 * What this guards: erasure is a legal obligation (DPDP), and until this
 * control existed the product could only honour it through curl. Two things
 * have to be true on the screen - the request goes to the erasure route with the
 * password the route demands, and the dialog says what survives, because "erase
 * my data" and "keep my invoices for tax" are both true and only one of them is
 * what a person expects.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { ContactDrawer } from '@/components/contacts/ContactDrawer';
import { renderScreen } from '@/test/render-screen';

vi.mock('@/lib/confirm-password', () => ({
  askForPassword: vi.fn(async () => 'harness_password'),
  passwordHeaders: (password: string) => ({ 'X-Confirm-Password': password }),
}));

const contact = {
  id: 7,
  name: 'Asha Rao',
  email: 'asha@example.com',
  phone: '+919000000007',
  company: null,
  owner_id: 1,
  source: 'manual',
  created_at: '2026-12-01T10:00:00+05:30',
} as never;

describe('erasing a customer\'s messages', () => {
  it('says nothing was there, in the same register, and takes the action away', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/contacts/7') return { data: contact } as never;
      return { data: [] } as never;
    });
    vi.spyOn(api, 'delete').mockResolvedValue({
      data: {
        status: 'erased',
        contact_id: 7,
        phone: '+919000000007',
        removed: { messages: 0, conversations: 0, tasks: 0 },
      },
    } as never);

    renderScreen(<ContactDrawer contactId={7} onClose={() => {}} />, '/contacts');

    fireEvent.click(await screen.findByRole('button', { name: 'Erase messages' }));
    const confirm = screen
      .getAllByRole('button', { name: 'Erase messages' })
      .find((node) => node.getAttribute('role') !== 'menuitem');
    if (!confirm) throw new Error('the dialog has no confirm button');
    fireEvent.click(confirm);

    // Neutral register, naming the number searched - not a warning, and not a
    // success either.
    expect(
      await screen.findByText(/Nothing was erased: this workspace holds no messages/i),
    ).toBeTruthy();
    // The sentence names the number it searched, so "nothing on this number" is
    // distinguishable from "no conversations found".
    expect(
      screen.getAllByText(/\+919000000007/).some((node) =>
        /Nothing was erased/i.test(node.textContent || ''),
      ),
    ).toBe(true);
    // The action is gone: pressing it again could only do the same thing.
    expect(screen.queryByRole('button', { name: 'Erase messages' })).toBeNull();
  });

  it('says what it keeps and calls the erasure route with the password', async () => {
    // Every GET the drawer makes: the contact, its deals, its consent summary.
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/contacts/7') return { data: contact } as never;
      return { data: [] } as never;
    });
    const remove = vi.spyOn(api, 'delete').mockResolvedValue({
      data: {
        status: 'erased',
        contact_id: 7,
        phone: '+919000000007',
        removed: { messages: 3, conversations: 1, tasks: 2, ai_calls: 2 },
      },
    } as never);

    renderScreen(<ContactDrawer contactId={7} onClose={() => {}} />, '/contacts');

    const button = await screen.findByRole('button', { name: 'Erase messages' });
    fireEvent.click(button);

    // The sentence that decides it: invoices stay, with the name they were
    // issued under.
    expect(await screen.findByText(/What it keeps/i)).toBeTruthy();
    expect(screen.getByText(/invoice is a tax record/i)).toBeTruthy();
    // The part nobody expects to lose: tasks written from the conversation.
    expect(screen.getByText(/Tasks written from those conversations go with them/i)).toBeTruthy();

    const confirm = screen
      .getAllByRole('button', { name: 'Erase messages' })
      .find((node) => node.getAttribute('role') !== 'menuitem');
    if (!confirm) throw new Error('the dialog has no confirm button');
    fireEvent.click(confirm);

    await waitFor(() => expect(remove).toHaveBeenCalled());
    const [url, options] = remove.mock.calls[remove.mock.calls.length - 1] as [
      string,
      { headers: Record<string, string> },
    ];
    expect(url).toBe('/privacy/customers/7');
    expect(options.headers['X-Confirm-Password']).toBe('harness_password');

    // Named, not summed: the sentence says what went, including the tasks and
    // the questions asked of the assistant that named this customer.
    expect(
      await screen.findByText(
        /3 messages, 1 conversation, 2 tasks, 2 assistant questions/i,
      ),
    ).toBeTruthy();
  });
});
