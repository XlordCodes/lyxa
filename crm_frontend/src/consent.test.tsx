/**
 * Consent on the contact: one line that says where the yes came from, and a
 * form that only appears while a yes is being recorded.
 *
 * What this guards: the line has to carry the source and the date, because that
 * is the record a workspace shows when somebody asks what a customer agreed to;
 * and recording a yes has to send the source rather than the sentence the old
 * panel demanded, because a required free-text field is the reason a yes went
 * unrecorded.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { ConsentPanel } from '@/components/contacts/ConsentPanel';
import { renderScreen } from '@/test/render-screen';

function summary(marketing: Record<string, unknown>) {
  const blank = { status: 'none', basis: null, source: null, wording: null, at: null, actor_id: null };
  return {
    whatsapp: { enquiry: blank, service: blank, marketing: { ...blank, ...marketing } },
    email: { enquiry: blank, service: blank, marketing: blank },
    sms: { enquiry: blank, service: blank, marketing: blank },
  };
}

describe('consent on the contact', () => {
  it('says where the yes came from and when', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: summary({
        status: 'granted',
        source: 'in_person',
        at: '2026-12-14T10:00:00+05:30',
      }),
    } as never);

    renderScreen(<ConsentPanel contactId={3} />, '/contacts');

    // The line exists while the query is still in flight, so wait for the answer
    // rather than reading whatever it said first.
    await waitFor(async () => {
      const line = await screen.findByTestId('consent-state');
      expect(line.textContent).toContain('Given');
      expect(screen.getByTestId('consent-effect').textContent).toContain('A campaign will message them');
      expect(line.textContent).toContain('told us in the shop');
      expect(line.textContent).toContain('14 Dec 2026');
    });
  });

  it('says when nothing has been recorded', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: summary({}) } as never);

    renderScreen(<ConsentPanel contactId={3} />, '/contacts');

    await waitFor(() =>
      expect(screen.getByTestId('consent-state').textContent).toBe('Not recorded'),
    );
    // The line has to say what happens next, not only what was recorded.
    expect(screen.getByTestId('consent-effect').textContent).toContain('A campaign will skip them');
    expect(screen.getByTestId('consent-effect').textContent).toContain('A reply');
  });

  it('records a yes with the source and no typed sentence', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: summary({}) } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: {} } as never);

    renderScreen(<ConsentPanel contactId={3} />, '/contacts');

    fireEvent.click(await screen.findByRole('button', { name: 'Record a yes' }));
    fireEvent.change(await screen.findByLabelText(/Where the yes came from/i), {
      target: { value: 'website' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save the yes' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/contacts/3/consent');
    expect(body).toMatchObject({
      channel: 'whatsapp',
      purpose: 'marketing',
      action: 'granted',
      source: 'website',
    });
    expect(body.wording).toBeUndefined();
  });
});
