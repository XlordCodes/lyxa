/**
 * A deal is priced in its own currency.
 *
 * What this guards: the workspace's currency used to be the only currency the
 * deals screens knew, so every deal on the board was printed with whatever code
 * the workspace happened to carry today. A deal now carries the code it was
 * written in. Two things have to hold - the table prints each row in that row's
 * code, and a page holding two currencies does not add them into one figure
 * with one symbol in front of it.
 */
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import { DealsTable } from '@/components/finance/DealsTable';
import { DealsKPI } from '@/components/finance/DealsKPI';
import { AuthContext } from '@/contexts/auth-context';
import type { User } from '@/contexts/auth-context';
import type { DealOut } from '@/types/crm';

const user = {
  id: 1,
  email: 'syed@example.com',
  name: 'Syed',
  role: 'admin',
  workspace_currency: 'INR',
} as unknown as User;

function deal(overrides: Partial<DealOut>): DealOut {
  return {
    id: 1,
    lead_id: null,
    value_cents: 120000,
    currency: 'INR',
    seller_id: null,
    tenant_id: 1,
    created_at: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

function renderWith(node: React.ReactElement) {
  return render(
    <MemoryRouter>
      <AuthContext.Provider value={{ user, isLoading: false } as never}>{node}</AuthContext.Provider>
    </MemoryRouter>,
  );
}

describe('a deal in its own currency', () => {
  it('prints each row in the code that row was written in', () => {
    renderWith(
      <DealsTable
        deals={[
          deal({ id: 1, value_cents: 500000, currency: 'USD' }),
          deal({ id: 2, value_cents: 250000, currency: 'INR' }),
        ]}
      />,
    );

    expect(screen.getByText('$5,000.00')).toBeTruthy();
    expect(screen.getByText('₹2,500.00')).toBeTruthy();
  });

  it('refuses to add two currencies into one figure', () => {
    renderWith(
      <DealsKPI
        deals={[
          deal({ id: 1, value_cents: 500000, currency: 'USD' }),
          deal({ id: 2, value_cents: 250000, currency: 'INR' }),
        ]}
      />,
    );

    expect(screen.getAllByText('Mixed currencies').length).toBeGreaterThan(0);
    expect(screen.queryByText('$7,500.00')).toBeNull();
    expect(screen.queryByText('₹7,500.00')).toBeNull();
  });

  it('adds them up when they do agree', () => {
    renderWith(
      <DealsKPI
        deals={[
          deal({ id: 1, value_cents: 500000, currency: 'USD' }),
          deal({ id: 2, value_cents: 250000, currency: 'USD' }),
        ]}
      />,
    );

    expect(screen.getAllByText('$7,500.00').length).toBeGreaterThan(0);
    expect(screen.queryByText('Mixed currencies')).toBeNull();
  });
});
