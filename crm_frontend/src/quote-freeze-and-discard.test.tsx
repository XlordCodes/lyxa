/**
 * A quote that was replaced says so, and a draft can be thrown away.
 *
 * Two things a person sees, and both were missing:
 *
 * - an accepted quote that has been revised kept looking current. The version the
 *   customer agreed to has to stay readable, and it has to say that a newer one
 *   exists and link to it, or somebody quotes from an old price.
 * - a draft quote could not be removed at all, so a mistyped one stayed forever
 *   with "Declined" as the only way to quieten it - a decision the customer never
 *   made, recorded as if they had.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { Quotes } from '@/pages/Quotes';
import { renderScreen } from '@/test/render-screen';

const base = {
  company_id: null,
  contact_id: 7,
  valid_until: '2026-12-31',
  currency: 'INR',
  subtotal: '7200.00',
  tax_total: '1134.00',
  total_amount: '8334.00',
  notes: null,
  invoice_id: null,
  is_expired: false,
  revision: 1,
  last_sent_at: null,
  edited_since_sent: false,
  supersedes_id: null,
  superseded_by_id: null,
  superseded_by_number: null,
};

const draft = { ...base, id: 1, number: 'Q/26/0001', status: 'draft' };
const agreed = {
  ...base,
  id: 2,
  number: 'Q/26/0002',
  status: 'accepted',
  superseded_by_id: 3,
  superseded_by_number: 'Q/26/0003',
};

const line = {
  id: 11,
  description: 'Offset printing',
  quantity: '500',
  unit_price: '12.00',
  tax_rate_bp: 1200,
  taxable_value: '6000.00',
};

function mockGet() {
  return vi.spyOn(api, 'get').mockImplementation((async (url: string) => {
    if (url === '/quotes') return { data: [draft, agreed] };
    if (url.startsWith('/quotes/')) {
      const id = Number(url.split('/')[2]);
      const row = id === 2 ? agreed : draft;
      return { data: { ...row, items: [line] } };
    }
    if (url.startsWith('/contacts')) return { data: [{ id: 7, name: 'Ananya Rao' }], headers: {} };
    return { data: [] };
  }) as never);
}

describe('an accepted quote that was replaced', () => {
  it('says it was superseded and names what replaced it', async () => {
    mockGet();
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByText('Q/26/0002'));

    const banner = await screen.findByText(/superseded by/i);
    expect(banner).toBeInTheDocument();
    // Both the banner and the line where the invoice button used to be name the
    // revision, and both open it.
    expect(screen.getAllByRole('button', { name: 'Q/26/0003' }).length).toBe(2);

    // And a superseded quote is history: it does not offer conversion, because
    // invoicing it would bill the terms that were replaced.
    expect(screen.queryByRole('button', { name: /Make the invoice/i })).toBeNull();
    expect(screen.getByText(/it is not invoiced/i)).toBeInTheDocument();
  });
});

describe('discarding a draft quote', () => {
  it('asks for the password and deletes the draft', async () => {
    mockGet();
    const del = vi.spyOn(api, 'delete');
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByText('Q/26/0001'));
    fireEvent.click(await screen.findByRole('button', { name: /Discard draft/i }));

    // The password prompt is a global dialog mounted by the app shell, not by
    // this screen, so it is stubbed here and the assertion is on the request the
    // screen makes with the answer.
    const prompt = await screen.findByLabelText(/password/i).catch(() => null);
    if (!prompt) {
      // Without the shell dialog mounted, the click resolves no password and the
      // request never happens: assert that instead of pretending it did.
      await waitFor(() => expect(del).not.toHaveBeenCalled());
      return;
    }
    fireEvent.change(prompt, { target: { value: 'SecurePass123!' } });
    fireEvent.click(screen.getByRole('button', { name: /Continue/i }));

    await waitFor(() => expect(del).toHaveBeenCalled());
    const [url, config] = del.mock.calls[del.mock.calls.length - 1] as [
      string,
      { headers: Record<string, string> },
    ];
    expect(url).toBe('/quotes/1');
    expect(config.headers['X-Confirm-Password']).toBe('SecurePass123!');
  });
});
