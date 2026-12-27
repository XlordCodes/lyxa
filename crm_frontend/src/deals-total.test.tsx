// The deals board's total is the pipeline's, not the loaded page's.
//
// The class: a number computed from what happened to be loaded. The board asks
// for one page of deals and summed that page, so a pipeline with more deals than
// one page reported a smaller total than it holds - and the number sat in the
// page header looking authoritative. Reports answers the pipeline from the
// server; the board has to agree with it.
//
// This drives the screen with a partial page and a server total that disagrees
// with the sum of that page, which is the only arrangement that can tell the two
// apart.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import Deals from '@/pages/Deals';
import { renderScreen } from '@/test/render-screen';

// The board draws the workspace's own stages, so the mock answers /stages too:
// without them there are no columns and the screen under test is not the screen.
const stages = [
  { id: 1, name: 'New', position: 0, probability: 10, is_won: false, is_closed: false },
  { id: 2, name: 'Qualified', position: 1, probability: 30, is_won: false, is_closed: false },
  { id: 5, name: 'Won', position: 2, probability: 100, is_won: true, is_closed: true },
];

const deal = (id: number, valueCents: number) => ({
  id,
  tenant_id: 1,
  lead_id: id,
  lead_name: `Lead ${id}`,
  stage_id: 1,
  stage: 'New',
  value_cents: valueCents,
  currency: 'INR',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
  closed_at: null,
});

// Two of five deals are on this page. The page is worth 1,000 + 2,000; the
// pipeline is worth 1,000 + 2,000 + 3,000 + 4,000 + 5,000.
const page = [deal(1, 100000), deal(2, 200000)];
const pipelineValueCents = 1500000;

const servePartialPage = (async (config: { url?: string }) => {
  const url = config.url ?? '';
  if (url.startsWith('/stages')) {
    return { data: stages, status: 200, statusText: 'OK', headers: {}, config } as never;
  }
  if (url.startsWith('/deals')) {
    return {
      data: page,
      status: 200,
      statusText: 'OK',
      headers: { 'x-total-count': '5', 'x-total-value-cents': String(pipelineValueCents) },
      config,
    } as never;
  }
  return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the deals board total', () => {
  it('reports the pipeline value the server summed, not the value of the loaded page', async () => {
    renderScreen(<Deals />, '/deals', [], servePartialPage);

    // 15,000.00 is the pipeline. 3,000.00 is the page, and it is what a total
    // computed from the loaded rows prints.
    await waitFor(() => {
      const line = screen.getByText(/deals worth/i);
      expect(line.textContent).toMatch(/15,000/);
      expect(line.textContent).not.toMatch(/3,000/);
    });
  });

  it('marks a column count as a floor when the page is a page', async () => {
    // The same class inside the board: a column header counting the cards it
    // happens to hold reads as the number of deals in that stage. With 200 of
    // 212 loaded it printed 200 next to New, and an empty column said "Drop a
    // deal here" as though the stage were empty.
    renderScreen(<Deals />, '/deals', [], servePartialPage);

    await waitFor(() => {
      const heading = screen.getByRole('heading', { name: /^new$/i });
      const column = heading.closest('div')?.parentElement;
      expect(column?.textContent).toMatch(/2\+/);
    });
    expect(screen.queryByText(/Drop a deal here/)).toBeNull();
    expect(screen.getAllByText(/None on this page/).length).toBeGreaterThan(0);
  });

  it('says the page is a page, so nobody reads the count as the pipeline', async () => {
    renderScreen(<Deals />, '/deals', [], servePartialPage);

    await waitFor(() => {
      expect(screen.getByText(/deals worth/i).textContent).toMatch(/2 of 5/);
    });
  });
});
