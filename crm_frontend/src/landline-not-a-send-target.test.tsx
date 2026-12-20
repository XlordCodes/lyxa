// src/landline-not-a-send-target.test.tsx
/**
 * A landline is a real number on a real customer, so the record keeps it - but
 * WhatsApp cannot deliver to one. The lead's WhatsApp tab used to show a send
 * box for any number at all, so the only way to find out was Meta refusing the
 * message, after the person had typed it and pressed send.
 */
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';

import { CommunicationTabs } from '@/components/pipeline/CommunicationTabs';

vi.mock('@/hooks/useCommunications', () => ({
  useLeadMessages: () => ({
    data: [],
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: () => undefined,
  }),
  useSendWhatsApp: () => ({ mutate: () => undefined, isPending: false }),
}));

const BASE = {
  id: 1,
  name: 'Sri Traders',
  email: null,
  status: 'new' as const,
  created_at: '2026-12-19T00:00:00Z',
  tenant_id: 1,
  owner_id: null,
};

function renderTabs(lead: Record<string, unknown>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CommunicationTabs lead={lead as never} />
    </QueryClientProvider>
  );
}

describe('a landline is not offered a send', () => {
  it('says why instead of showing a send box', () => {
    renderTabs({ ...BASE, phone: '+914424441234', whatsapp_reachable: false });

    expect(screen.getByTestId('landline-notice').textContent).toContain('landline');
    expect(screen.queryByPlaceholderText('Type a message...')).toBeNull();
  });

  it('still offers a send box to a mobile', () => {
    renderTabs({ ...BASE, phone: '+919000000001', whatsapp_reachable: true });

    expect(screen.queryByTestId('landline-notice')).toBeNull();
    expect(screen.getByPlaceholderText('Type a message...')).toBeTruthy();
  });
});
