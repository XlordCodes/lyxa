/**
 * The messages a per-minute limit stopped can be sent again.
 *
 * What this guards: a held row kept its reason for ever, and the only way to
 * send it was to build the campaign again - which messages everybody else twice.
 * The campaign report now offers the second attempt, and the button has to call
 * the route for the campaign it is showing.
 *
 * The second test is the one that matters for the words: a campaign a worker
 * still has cannot be re-queued, and the screen must not offer a button that the
 * server will refuse.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { CampaignReport } from '@/pages/Campaigns';
import { Sheet, SheetContent } from '@/components/ui/sheet';
import type { CampaignDetail } from '@/hooks/useCampaigns';
import { renderScreen } from '@/test/render-screen';

function campaign(overrides: Partial<CampaignDetail> = {}): CampaignDetail {
  return {
    id: 7,
    name: 'March offer',
    channel: 'whatsapp',
    template_name: 'order_ready',
    language_code: 'en_US',
    status: 'held',
    scheduled_at: null,
    created_at: '2026-12-01T10:00:00+05:30',
    completed_at: '2026-12-01T10:04:00+05:30',
    counts: { sent: 4, held: 2, skipped: 1 },
    personalisation: [],
    segment: null,
    recipients: 7,
    reasons: [],
    delivered: [],
    delivered_total: 0,
    not_sent: [],
    not_sent_total: 0,
    ...overrides,
  };
}

/**
 * The report is drawn inside the campaign's sheet, so it is rendered in one
 * here: the sheet supplies the dialog context its header needs.
 */
function report(campaignDetail: CampaignDetail) {
  return (
    <Sheet open>
      <SheetContent>
        <CampaignReport campaign={campaignDetail} />
      </SheetContent>
    </Sheet>
  );
}

describe('sending the stopped messages again', () => {
  it('says how many were stopped and posts to this campaign', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue({
      data: { requeued: 2, campaign: campaign({ status: 'queued', counts: { sent: 4, pending: 2, skipped: 1 } }) },
    } as never);

    renderScreen(report(campaign()), '/campaigns');

    expect(await screen.findByText('2 messages were stopped by the per-minute limit.')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Send them again' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/campaigns/7/resend-held');
  });

  it('does not offer it while a worker still has the campaign', async () => {
    const post = vi.spyOn(api, 'post');

    renderScreen(report(campaign({ status: 'running' })), '/campaigns');

    expect(await screen.findByText('They can go out once this campaign has finished.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Send them again' })).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('offers nothing when nothing was stopped', async () => {
    renderScreen(report(campaign({ counts: { sent: 6, skipped: 1 } })), '/campaigns');

    expect(await screen.findByText(/recipients in total/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Send them again' })).toBeNull();
  });
});
