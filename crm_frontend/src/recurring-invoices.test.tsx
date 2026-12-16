/**
 * Recurring invoices on the Finance page.
 *
 * What is guarded: a schedule that stopped says why on its own row rather than
 * looking healthy; run-now issues through the route and names what happened; the
 * pause and end actions call the routes they claim to; and the create form
 * refuses a schedule with no customer or no priced line, because a standing
 * instruction that bills nobody is worse than none.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import api from '@/lib/api';
import { RecurringCard } from '@/components/finance/RecurringCard';
import { renderScreen } from '@/test/render-screen';

const active = {
  id: 1,
  name: 'Monthly retainer',
  contact_id: 7,
  contact_name: 'Ananya Rao',
  frequency: 'monthly',
  interval_count: 1,
  start_on: '2026-12-01',
  next_run_on: '2026-12-01',
  end_on: null,
  due_in_days: 15,
  send_email: false,
  status: 'active',
  last_error: null,
  last_invoice_id: 41,
  is_due: true,
  total: '25000.00',
};

const stopped = {
  ...active,
  id: 2,
  name: 'AMC - Chennai Print',
  status: 'paused',
  last_error: 'Vikram Chandran has no state on their address, so the place of supply is unknown.',
  last_invoice_id: null,
  is_due: false,
};

function mockGet(rows: unknown[] = [active, stopped]) {
  return vi.spyOn(api, 'get').mockImplementation((async (url: string) => {
    if (url.startsWith('/finance/recurring-invoices')) return { data: rows };
    if (url.startsWith('/contacts')) return { data: [{ id: 7, name: 'Ananya Rao' }], headers: {} };
    return { data: [] };
  }) as never);
}

describe('recurring invoices', () => {
  it('lists what bills itself, with the customer and the cadence', async () => {
    mockGet();
    renderScreen(<RecurringCard />, '/finance');

    expect(await screen.findByText('Monthly retainer')).toBeInTheDocument();
    // Both rows name the same customer, so this is a count rather than a find.
    expect(screen.getAllByText(/Ananya Rao · Every month/).length).toBe(2);
    expect(screen.getByText(/last invoice #41/)).toBeInTheDocument();
  });

  it('shows why a schedule stopped, on its own row', async () => {
    mockGet();
    renderScreen(<RecurringCard />, '/finance');

    const row = await screen.findByText('AMC - Chennai Print');
    expect(row).toBeInTheDocument();
    expect(screen.getByText(/Stopped: .*place of supply is unknown/)).toBeInTheDocument();
    expect(screen.getAllByText('paused').length).toBeGreaterThan(0);
  });

  it('says there is nothing on a cadence yet, rather than showing an empty box', async () => {
    mockGet([]);
    renderScreen(<RecurringCard />, '/finance');

    expect(await screen.findByText(/Nothing is billed on a cadence yet/i)).toBeInTheDocument();
  });

  it('issues an invoice now through the run-now route', async () => {
    mockGet();
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: active } as never);
    renderScreen(<RecurringCard />, '/finance');

    const row = (await screen.findByText('Monthly retainer')).closest('li') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: /Run now/i }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/finance/recurring-invoices/1/run-now');
  });

  it('pauses a running schedule and ends one', async () => {
    mockGet();
    const patch = vi.spyOn(api, 'patch').mockResolvedValue({ data: active } as never);
    const del = vi.spyOn(api, 'delete').mockResolvedValue({ data: { ...active, status: 'ended' } } as never);
    renderScreen(<RecurringCard />, '/finance');

    const row = (await screen.findByText('Monthly retainer')).closest('li') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: /^Pause$/ }));
    await waitFor(() => expect(patch).toHaveBeenCalled());
    expect(patch.mock.calls[0][0]).toBe('/finance/recurring-invoices/1');
    expect(patch.mock.calls[0][1]).toEqual({ status: 'paused' });

    fireEvent.click(within(row).getByRole('button', { name: /^End$/ }));
    await waitFor(() => expect(del).toHaveBeenCalledWith('/finance/recurring-invoices/1'));
  });

  it('refuses a schedule with no customer, and one with no priced line', async () => {
    mockGet();
    renderScreen(<RecurringCard />, '/finance');

    fireEvent.click(await screen.findByRole('button', { name: /New schedule/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Retainer' } });
    fireEvent.click(screen.getByRole('button', { name: /Save schedule/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/pick the contact/i);

    await within(screen.getByLabelText('Customer')).findByText('Ananya Rao');
    fireEvent.change(screen.getByLabelText('Customer'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: /Save schedule/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/at least one line/i);
  });

  it('saves a schedule with its cadence and its lines', async () => {
    mockGet();
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: active } as never);
    renderScreen(<RecurringCard />, '/finance');

    fireEvent.click(await screen.findByRole('button', { name: /New schedule/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Monthly retainer' } });
    await within(screen.getByLabelText('Customer')).findByText('Ananya Rao');
    fireEvent.change(screen.getByLabelText('Customer'), { target: { value: '7' } });
    fireEvent.change(screen.getByLabelText('Repeats'), { target: { value: 'quarterly' } });
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'Support retainer' } });
    fireEvent.change(screen.getByLabelText('Price'), { target: { value: '25000.00' } });
    fireEvent.change(screen.getByLabelText(/Tax percent/i), { target: { value: '18' } });
    fireEvent.click(screen.getByRole('button', { name: /Save schedule/i }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/finance/recurring-invoices');
    expect(body.frequency).toBe('quarterly');
    expect(body.contact_id).toBe(7);
    expect(body.items).toEqual([
      { description: 'Support retainer', quantity: '1', unit_price: '25000.00', tax_rate_bp: 1800 },
    ]);
  });
});
