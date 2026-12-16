/**
 * Payment reminders on the finance screen.
 *
 * What this guards: the switch is off until somebody presses it, the preview
 * shows the server's own plan for the next sweep, and one invoice can be taken
 * out of the cadence without turning the whole thing off.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { DunningCard } from '@/components/finance/DunningCard';
import { ReceivablesBoard } from '@/components/finance/ReceivablesBoard';
import { Finance } from '@/pages/Finance';
import { renderScreen } from '@/test/render-screen';

const planned = {
  invoice_id: 5,
  invoice_number: 'INV/26/0001',
  contact_id: 9,
  contact_name: 'Ananya Rao',
  to_email: 'ananya@example.com',
  step: 3,
  days_from_due: 14,
  due_on: '2026-12-02',
  outstanding: '1000.00',
  currency: 'INR',
  subject: 'Invoice INV/26/0001 is still unpaid',
  body: 'Hello Ananya Rao,\nInvoice INV/26/0001 is now 14 days past its due date.\nAmount due: ₹1,000.00',
};

describe('payment reminders', () => {
  it('is off by default and says what would go out if it were on', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: { enabled: false, planned: [planned] } } as never);

    renderScreen(<DunningCard />, '/finance');

    // The switch reads Off before the answer arrives, so wait for the row that
    // only exists once the preview has been read.
    expect(await screen.findByText('Ananya Rao')).toBeInTheDocument();
    // The row shows the email, not a paraphrase of it: the subject as the
    // customer reads it, and the amount formatted for the invoice's currency.
    expect(screen.getByText('Invoice INV/26/0001 is still unpaid')).toBeInTheDocument();
    expect(screen.getByText(/Amount due: ₹1,000\.00/)).toBeInTheDocument();
    expect(screen.getByTestId('dunning-state').textContent).toBe('Off');
    expect(screen.getByText(/Would go out today if this were on/i)).toBeInTheDocument();
  });

  it('turning it on sends the switch and nothing else', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: { enabled: false, planned: [] } } as never);
    const patch = vi.spyOn(api, 'patch').mockResolvedValue({ data: { enabled: true, planned: [] } } as never);

    renderScreen(<DunningCard />, '/finance');

    const toggle = await screen.findByRole('button', { name: 'Turn reminders on' });
    await waitFor(() => expect(toggle).not.toBeDisabled());
    fireEvent.click(toggle);

    await waitFor(() => expect(patch).toHaveBeenCalled());
    const [url, body] = patch.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/finance/dunning');
    expect(body).toEqual({ enabled: true });
  });

  it('stops chasing one invoice from the row', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: { enabled: true, planned: [planned] } } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { enabled: true, planned: [] } } as never);

    renderScreen(<DunningCard />, '/finance');

    const stop = await screen.findByRole('button', { name: /Stop chasing invoice INV\/26\/0001/i });
    await waitFor(() => expect(stop).not.toBeDisabled());
    fireEvent.click(stop);

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/finance/invoices/5/chase');
    expect(post.mock.calls[0][1]).toEqual({ stopped: true });
  });
});

describe('a table that scrolls at a narrow width', () => {
  it('can be reached by keyboard', async () => {
    // At 640 the receivables board is wider than its card. Without a tab stop
    // the columns past the edge are unreachable without a mouse, which is the
    // same defect the invoice table had.
    vi.spyOn(api, 'get').mockResolvedValue({
      data: {
        rows: [
          {
            contact_id: 1,
            contact_name: 'Ananya Rao',
            phone: '+919000000011',
            currency: 'INR',
            outstanding: '368328.00',
            invoice_count: 6,
            oldest_days: 9,
          },
        ],
        total_outstanding: '368328.00',
      },
    } as never);

    renderScreen(<ReceivablesBoard />, '/finance');
    const board = await screen.findByRole('region', { name: /Receivables board, scrollable/i });
    expect(board).toHaveAttribute('tabindex', '0');
  });
});

describe('the reminders switch is reachable before the first invoice exists', () => {
  it('shows the card on an empty Finance page', async () => {
    // The card used to live inside the invoice list's ready state, so a
    // workspace with no invoices - the one that has not thought about
    // reminders yet - could not see the switch at all.
    vi.spyOn(api, 'get').mockImplementation((async (url: string) => {
      if (url.startsWith('/finance/invoices')) return { data: { items: [], total: 0 }, headers: {} };
      if (url === '/finance/dunning') return { data: { enabled: false, planned: [] } };
      if (url.startsWith('/finance/receivables')) return { data: { customers: [], total_outstanding: '0' } };
      return { data: [] };
    }) as never);

    renderScreen(<Finance />, '/finance');

    expect(await screen.findByRole('region', { name: /Payment reminders/i })).toBeInTheDocument();
    // The mock answers the invoice list with nothing, so this is the empty
    // workspace: the switch is still there.
    expect(screen.getByRole('button', { name: /Turn reminders on/i })).toBeInTheDocument();
  });
});
