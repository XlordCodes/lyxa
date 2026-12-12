// src/a11y.test.tsx
/**
 * An accessibility check that runs in CI.
 *
 * The checklist asks for exactly this: break a label on purpose and see the
 * build fail. So the test renders the pieces a screen is built from, puts the
 * result through axe, and fails on any serious or critical finding. A field
 * whose label stops being associated with it, a button with no name, a dialog
 * with no heading - all of those are caught here, on the machine, before a
 * person meets them.
 *
 * What this cannot see: contrast and layout. jsdom has no pixels, so axe's
 * colour rules are off; those are checked by looking at the screen, which is
 * still the only way to catch them.
 */

import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import axe, { type AxeResults } from 'axe-core';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { EmptyState } from '@/components/ui/empty-state';
import { ListState } from '@/components/ui/list-state';
import { Pagination } from '@/components/ui/pagination';
import { StatusPill } from '@/components/ui/status-pill';

/** Colour rules need a rendered page with real CSS; jsdom has neither. */
const RULES = {
  'color-contrast': { enabled: false },
  'color-contrast-enhanced': { enabled: false },
};

async function check(container: HTMLElement): Promise<AxeResults> {
  return axe.run(container, {
    rules: RULES,
    resultTypes: ['violations'],
  });
}

function serious(results: AxeResults): string[] {
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.help} (${v.nodes.length} node(s))`);
}

describe('the pieces a screen is built from', () => {
  it('a labelled field and a button pass axe', async () => {
    const { container } = render(
      <form aria-label="New contact">
        <Label htmlFor="name">Name</Label>
        <Input id="name" name="name" />
        <Label htmlFor="email">Email</Label>
        <Input id="email" name="email" type="email" />
        <Button type="submit">Save contact</Button>
      </form>,
    );

    expect(serious(await check(container))).toEqual([]);
  });

  it('a field whose label is not tied to it is a finding', async () => {
    // The same field, with the label pointing at nothing. This is the failure
    // the checklist names: the screen still looks right, and a screen reader
    // user hears an unnamed box.
    const { container } = render(
      <div>
        <Label htmlFor="missing">Name</Label>
        <Input id="name" name="name" />
      </div>,
    );

    const findings = serious(await check(container));
    expect(findings.some((f) => f.startsWith('label'))).toBe(true);
  });

  it('a button with no name is a finding', async () => {
    const { container } = render(
      <Button aria-label="" size="icon">
        <svg aria-hidden="true" />
      </Button>,
    );

    const findings = serious(await check(container));
    expect(findings.some((f) => f.startsWith('button-name'))).toBe(true);
  });

  it('the list states are readable in all four shapes', async () => {
    const { container } = render(
      <div>
        <ListState status="empty" emptyTitle="Nothing here yet" emptyBody="Add one to begin." />
        <ListState status="error" noun="contacts" error={new Error('the server said no')} />
        <ListState status="ready">
          <table>
            <caption className="sr-only">Contacts</caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Asha Rao</td>
                <td>asha@example.com</td>
              </tr>
            </tbody>
          </table>
        </ListState>
        <EmptyState title="No deals" body="A deal appears once a lead is qualified." />
      </div>,
    );

    expect(serious(await check(container))).toEqual([]);
  });

  it('a status pill says its state in words, not only in colour', async () => {
    const { container, getByText } = render(
      <div>
        <StatusPill tone="positive">paid</StatusPill>
        <StatusPill tone="risk">overdue</StatusPill>
      </div>,
    );

    expect(getByText('paid')).toBeInTheDocument();
    expect(getByText('overdue')).toBeInTheDocument();
    expect(serious(await check(container))).toEqual([]);
  });

  it('the page controls are named', async () => {
    const { container } = render(
      <Pagination page={2} pageSize={25} total={60} noun="contacts" onPageChange={() => {}} />,
    );

    expect(serious(await check(container))).toEqual([]);
  });
});
