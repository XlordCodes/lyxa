// src/test/render-screen.tsx
/**
 * Render a whole screen for an accessibility check.
 *
 * The components test next to this one checks the pieces a screen is built from
 * - a labelled input, a named button. That is not the same claim as "the inbox
 * can be used", because the failures people actually hit live in the composition:
 * a heading level skipped, a landmark with no name, an icon button nobody
 * labelled. So this renders the real page component inside the providers it
 * expects, with the API answering from fixtures captured from the running
 * application.
 *
 * The fixtures are captured responses, not invented ones: a page rendered
 * against a shape it does not expect falls back to an error state, and axe then
 * reports a clean screen that is not the screen. Each test therefore also
 * asserts the page reached its own heading before axe runs.
 */

import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';

import { AuthContext } from '@/contexts/auth-context';
import type { User } from '@/contexts/auth-context';
import api from '@/lib/api';

import bulkQuota from './fixtures/bulk_quota.json';
import contacts from './fixtures/contacts.json';
import conversations from './fixtures/conversations.json';
import deals from './fixtures/deals.json';
import dealStages from './fixtures/deal_stages.json';
import followups from './fixtures/followups.json';
import invoices from './fixtures/invoices.json';
import kpis from './fixtures/kpis.json';
import leads from './fixtures/leads.json';
import modules from './fixtures/modules.json';
import notifications from './fixtures/notifications.json';
import products from './fixtures/products.json';
import tasks from './fixtures/tasks';
import companies from './fixtures/companies.json';
import receivables from './fixtures/receivables.json';
import quotes from './fixtures/quotes.json';
import roles from './fixtures/roles.json';
import savedReplies from './fixtures/saved_replies.json';
import segments from './fixtures/segments.json';
import tenant from './fixtures/tenant.json';
import whatsappStatus from './fixtures/whatsapp_status.json';

/** Longest prefix wins, so /contacts/1/consent does not answer as /contacts. */
const FIXTURES: Array<[string, unknown]> = [
  ['/analytics/dashboard/kpis', kpis],
  ['/audit/activity', { items: [] }],
  ['/auth/roles', roles],
  ['/bulk/quota', bulkQuota],
  ['/companies', companies],
  ['/contacts', contacts],
  ['/deals', deals],
  ['/stages', dealStages],
  ['/finance/invoices', invoices],
  ['/finance/receivables', receivables],
  ['/inbox/conversations', conversations],
  ['/inventory/products', products],
  ['/tasks', tasks],
  ['/inbox/followups', followups],
  ['/leads', leads],
  ['/modules', modules],
  ['/notifications', notifications],
  ['/saved-replies', savedReplies],
  ['/quotes', quotes],
  ['/segments', segments],
  ['/tenants/1', tenant],
  ['/whatsapp/status', whatsappStatus],
];

FIXTURES.sort((a, b) => b[0].length - a[0].length);

export const adminUser: User = {
  id: 1,
  email: 'admin@example.com',
  name: 'Workspace Admin',
  tenant_id: 1,
  role_id: 1,
  role_name: 'admin',
  role: { name: 'admin' },
  created_at: '2026-01-01T00:00:00Z',
  workspace_currency: 'INR',
};

/**
 * Answer every request from the captured fixtures instead of the network.
 *
 * An override answers one prefix for this render only: a screen whose action
 * depends on a workspace state the captured fixtures do not have (payment
 * connected, for one) needs that state to test the action at all, and changing
 * the shared fixture would quietly change every other screen test with it.
 */
export function installFixtures(overrides: Array<[string, unknown]> = []) {
  const table = [...overrides, ...FIXTURES].sort((a, b) => b[0].length - a[0].length);
  api.defaults.adapter = async (config) => {
    const url = config.url ?? '';
    const hit = table.find(([prefix]) => url.startsWith(prefix));
    return {
      data: hit ? hit[1] : [],
      status: 200,
      statusText: 'OK',
      headers: {},
      config,
    } as never;
  };
}

export function renderScreen(
  ui: ReactElement,
  route = '/',
  overrides: Array<[string, unknown]> = [],
  // A whole adapter, for a screen whose answer is not just a body: a header the
  // fixtures never carry (a total, a truncation flag) cannot be expressed as an
  // override entry, and a test that cannot send the header cannot check what the
  // screen does with it.
  adapter?: typeof api.defaults.adapter,
) {
  installFixtures(overrides);
  if (adapter) api.defaults.adapter = adapter;
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  const auth = {
    user: adminUser,
    token: 'test-token',
    isAuthenticated: true,
    isLoading: false,
    login: async () => ({ mfaRequired: false }),
    loginWithSecondFactor: async () => {},
    register: async () => {},
    logout: async () => {},
    updateUser: () => {},
    refreshUser: async () => {},
  };

  return render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}
