// The board draws the workspace's own stages, not six words baked into the screen.
//
// The class this closes: a screen that decides the vocabulary. The board used to
// render a hardcoded New/Qualified/Proposal/Negotiation/Won/Lost, so a business
// that renamed a stage or added one saw its deals in the wrong columns - or not at
// all. The stages are rows now and the screen asks for them.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import Deals from '@/pages/Deals';
import { renderScreen } from '@/test/render-screen';

// One business's own board: a renamed stage, an invented one, and a stage nobody
// is in.
const stages = [
  { id: 11, name: 'Enquiry', position: 0, probability: 10, is_won: false, is_closed: false },
  { id: 12, name: 'Site visit', position: 1, probability: 40, is_won: false, is_closed: false },
  { id: 13, name: 'Awaiting PO', position: 2, probability: 80, is_won: false, is_closed: false },
  { id: 14, name: 'Paid', position: 3, probability: 100, is_won: true, is_closed: true },
];

const deal = (id: number, stageId: number, name: string) => ({
  id,
  tenant_id: 1,
  lead_id: id,
  lead_name: `Lead ${id}`,
  stage_id: stageId,
  stage: name,
  value_cents: 100000,
  currency: 'INR',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
});

const page = [deal(1, 12, 'Site visit'), deal(2, 13, 'Awaiting PO')];

const serve = (async (config: { url?: string }) => {
  const url = config.url ?? '';
  if (url.startsWith('/stages')) {
    return { data: stages, status: 200, statusText: 'OK', headers: {}, config } as never;
  }
  if (url.startsWith('/deals')) {
    return {
      data: page,
      status: 200,
      statusText: 'OK',
      headers: { 'x-total-count': '2', 'x-total-value-cents': '200000' },
      config,
    } as never;
  }
  return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe("the deals board draws this workspace's stages", () => {
  it('names a deal with no lead after its customer, never "Lead #null"', async () => {
    // A repeat order from an existing customer has a contact and no lead, which is
    // an ordinary deal. The card printed the absent lead id anyway: "Lead #null"
    // over the customer's own name, which is a number at a person.
    const contactDeal = {
      ...deal(3, 11, 'Enquiry'),
      lead_id: null,
      lead_name: null,
      contact_name: 'Meera Textiles',
    };
    const withContact = (async (config: { url?: string }) => {
      const url = config.url ?? '';
      if (url.startsWith('/stages')) {
        return { data: stages, status: 200, statusText: 'OK', headers: {}, config } as never;
      }
      if (url.startsWith('/deals')) {
        return {
          data: [contactDeal],
          status: 200,
          statusText: 'OK',
          headers: { 'x-total-count': '1', 'x-total-value-cents': '100000' },
          config,
        } as never;
      }
      return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
    }) as never;
    renderScreen(<Deals />, '/deals', [], withContact);

    await waitFor(() => {
      expect(screen.getByText('Meera Textiles')).toBeTruthy();
    });
    expect(screen.queryByText(/null/)).toBeNull();
    expect(screen.getAllByText('No lead linked').length).toBeGreaterThan(0);
  });

  it('names the columns the workspace has, including one it invented', async () => {
    renderScreen(<Deals />, '/deals', [], serve);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /^Enquiry$/ })).toBeTruthy();
    });
    for (const name of ['Site visit', 'Awaiting PO', 'Paid']) {
      expect(screen.getByRole('heading', { name: new RegExp(`^${name}$`) })).toBeTruthy();
    }
  });

  it('does not draw a column the workspace does not have', async () => {
    renderScreen(<Deals />, '/deals', [], serve);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /^Enquiry$/ })).toBeTruthy();
    });
    // The six words the product used to hardcode, none of which this business uses.
    for (const gone of ['New', 'Qualified', 'Proposal', 'Negotiation', 'Won', 'Lost']) {
      expect(screen.queryByRole('heading', { name: new RegExp(`^${gone}$`) })).toBeNull();
    }
  });
});
