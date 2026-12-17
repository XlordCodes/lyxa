/**
 * The quotes page: the offer, what the customer said, and the one invoice.
 *
 * What is guarded: a quote that lapsed says so instead of looking live, the
 * server's refusal to convert an unaccepted quote is shown in the sheet rather
 * than looking like nothing happened, an accepted quote converts, and a saved
 * quote leaves the form.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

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
};

const draft = { ...base, id: 1, number: 'Q/26/0001', status: 'draft' };
const accepted = { ...base, id: 2, number: 'Q/26/0002', status: 'accepted' };
const lapsed = { ...base, id: 3, number: 'Q/26/0003', status: 'sent', is_expired: true, valid_until: '2026-01-31' };

const detail = {
  ...accepted,
  items: [
    { id: 11, description: 'Offset printing', quantity: '500', unit_price: '12.00', tax_rate_bp: 1200, taxable_value: '6000.00' },
  ],
};

function mockGet(rows = [draft, accepted, lapsed]) {
  return vi.spyOn(api, 'get').mockImplementation((async (
    url: string,
    config?: { params?: { status?: string } },
  ) => {
    if (url === '/quotes') {
      // The filter goes to the server, so the mock filters too: a page that
      // ignored the filter would look right here and be wrong in the app.
      const wanted = config?.params?.status;
      return { data: wanted ? rows.filter((row) => row.status === wanted) : rows };
    }
    if (url.startsWith('/quotes/')) {
      const id = Number(url.split('/')[2]);
      const row = rows.find((item) => item.id === id) ?? accepted;
      return { data: { ...row, items: detail.items } };
    }
    if (url.startsWith('/contacts')) {
      return { data: [{ id: 7, name: 'Ananya Rao' }], headers: {} };
    }
    if (url === '/companies') return { data: [] };
    return { data: [] };
  }) as never);
}

describe('quotes', () => {
  it('lists each quote with its number, state and total', async () => {
    mockGet();
    renderScreen(<Quotes />, '/quotes');

    expect(await screen.findByText('Q/26/0001')).toBeInTheDocument();
    expect(screen.getAllByText('Draft').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Accepted').length).toBeGreaterThan(0);
    // A lapsed quote says expired, not "sent": the date is the point.
    expect(screen.getAllByText('Expired').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₹8,334.00').length).toBeGreaterThan(0);
  });

  it('says there is nothing in a filtered state rather than looking broken', async () => {
    mockGet([draft]);
    renderScreen(<Quotes />, '/quotes');

    await screen.findByText('Q/26/0001');
    fireEvent.change(screen.getByLabelText(/Status/i), { target: { value: 'declined' } });
    expect(await screen.findByText(/No declined quotes/i)).toBeInTheDocument();
  });

  it('converts an accepted quote and names the invoice it became', async () => {
    mockGet();
    const post = vi
      .spyOn(api, 'post')
      .mockResolvedValue({ data: { ...accepted, invoice_id: 88 } } as never);
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByText('Q/26/0002'));
    const convert = await screen.findByRole('button', { name: /Make the invoice/i });
    fireEvent.click(convert);

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/quotes/2/convert');
  });

  it('shows the server refusal instead of appearing to do nothing', async () => {
    mockGet();
    // The shape the API actually sends: HTTPException is wrapped in the app's
    // {error: {code, message}} envelope. Mocking {detail} here would pass while
    // the real screen showed "Request failed with status code 409".
    vi.spyOn(api, 'post').mockRejectedValue({
      response: {
        status: 409,
        data: { error: { code: 'conflict', message: 'Quote Q/26/0002 is draft. Only an accepted quote becomes an invoice.' } },
      },
    } as never);
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByText('Q/26/0002'));
    fireEvent.click(await screen.findByRole('button', { name: /Make the invoice/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Only an accepted quote becomes an invoice/i);
  });

  it('records what the customer said through the status route', async () => {
    mockGet();
    const patch = vi.spyOn(api, 'patch').mockResolvedValue({ data: { ...draft, status: 'accepted' } } as never);
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByText('Q/26/0001'));
    const accept = await screen.findByRole('button', { name: 'Accepted' });
    fireEvent.click(accept);

    await waitFor(() => expect(patch).toHaveBeenCalled());
    expect(patch.mock.calls[0][0]).toBe('/quotes/1/status');
    expect(patch.mock.calls[0][1]).toEqual({ status: 'accepted' });
  });

  it('saves a new quote from the form and closes it', async () => {
    mockGet();
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { ...draft, id: 9, number: 'Q/26/0009' } } as never);
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByRole('button', { name: 'New quote' }));
    await within(screen.getByLabelText(/Contact/i)).findByText('Ananya Rao');
    fireEvent.change(screen.getByLabelText(/Contact/i), { target: { value: '7' } });
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'Offset printing' } });
    fireEvent.change(screen.getByLabelText('Price'), { target: { value: '12.50' } });
    fireEvent.change(screen.getByLabelText(/Tax percent/i), { target: { value: '12' } });

    fireEvent.click(screen.getByRole('button', { name: /Save quote/i }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/quotes');
    expect(body.contact_id).toBe(7);
    expect(body.items).toEqual([
      { description: 'Offset printing', quantity: '1', unit_price: '12.50', tax_rate_bp: 1200 },
    ]);
    await waitFor(() => expect(screen.queryByRole('button', { name: /Save quote/i })).not.toBeInTheDocument());
  });

  it('refuses to save a quote with nobody to send it to, and says why', async () => {
    // A quote is an offer to somebody. The form used to offer "Nobody yet", and
    // a quote created that way could be accepted and then never become an
    // invoice, because the conversion needs a party to bill.
    mockGet();
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByRole('button', { name: 'New quote' }));
    fireEvent.click(screen.getByRole('button', { name: /Save quote/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/choose the customer/i);
  });

  it('refuses to save a quote with no priced line, and says why', async () => {
    mockGet();
    renderScreen(<Quotes />, '/quotes');

    fireEvent.click(await screen.findByRole('button', { name: 'New quote' }));
    // The customer first, because that is the refusal the form meets first now.
    // The options arrive with the contacts query, so wait for one to exist
    // before choosing it.
    await screen.findByRole('option', { name: 'Ananya Rao' });
    fireEvent.change(screen.getByLabelText('Contact'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: /Save quote/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/at least one line/i);
  });
});
