// src/tables-at-640.test.tsx
/**
 * The tables whose last column holds the control, on a screen too narrow for it.
 *
 * The class: a table wider than the screen, where the column past the right edge
 * holds the only control on the row. Three screens had it and each failed a
 * different way - the invoice register scrolled and was a tab stop, the deals
 * list scrolled but was not one, and the audit trail had `overflow-hidden`,
 * which does not scroll at all, so its last column was simply cut off. A
 * screenshot catches the third and a keyboard catches the second; a test that
 * reads the wrapper catches all three, which is why each screen gets one.
 *
 * jsdom has no layout, so this cannot prove a column fits at 640. It proves the
 * region that makes it reachable is there, is scrollable, and is a tab stop with
 * a name - the three things the fix added. The look at 640 in a browser is a
 * separate check and this file says so rather than implying it.
 */
import { describe, expect, it } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';

import Deals from '@/pages/Deals';
import { Finance } from '@/pages/Finance';
import { Audit } from '@/pages/Audit';
import { renderScreen } from '@/test/render-screen';

/** The wrapper, checked for what makes it usable rather than merely present. */
async function scrollRegion(label: string) {
  // The fixtures resolve a tick after the heading: give the query its time
  // rather than asserting against a screen that is still loading.
  const region = await screen.findByRole('region', { name: label }, { timeout: 4000 });
  expect(region.getAttribute('tabindex')).toBe('0');
  expect(region.className).toContain('overflow-x-auto');
  // overflow-hidden is the defect this replaced: it clips and cannot scroll.
  expect(region.className).not.toContain('overflow-hidden');
  return region;
}

const auditRow = {
  id: 1,
  tenant_id: 1,
  actor_id: 1,
  actor: { email: 'admin@example.com' },
  entity: 'Contact',
  entity_id: 7,
  action: 'update',
  changes: { name: ['Asha Rao', 'Asha R'] },
  created_at: '2026-12-19T10:00:00Z',
};

describe('a table that is wider than the screen it is on', () => {
  it('keeps the invoice register reachable at 640', async () => {
    renderScreen(<Finance />, '/finance');
    await screen.findByRole('heading', { name: 'Finance' });
    await scrollRegion('Invoice table, scrollable');
  });

  it('keeps the deals list reachable at 640', async () => {
    renderScreen(<Deals />, '/deals');
    await screen.findByRole('heading', { name: 'Deals' });
    // The screen opens on the board; the table is the list view, which is the
    // one with a last column to clip.
    fireEvent.click(await screen.findByRole('button', { name: 'List' }));
    await scrollRegion('Deals table, scrollable');
  });

  it('keeps the audit trail reachable at 640', async () => {
    // The shared fixture answers /audit/logs with an empty array, and an empty
    // trail renders the empty state instead of the table. One row is what makes
    // the table exist at all.
    renderScreen(<Audit />, '/audit', [['/audit/logs', [auditRow]]]);
    await screen.findByRole('heading', { name: 'Audit trail' });
    await scrollRegion('Audit trail, scrollable');
  });
});
