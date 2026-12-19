// A thread names its contact, or says it does not know the number.
//
// The class: the inbox showing a raw number where the workspace has a person.
// The header printed the number the thread arrived with, so a rep reading a
// customer's message saw a phone number and had to look them up by hand. A
// number nobody has saved is the other half: it is not a blank, it is a
// stranger, and the way to turn one into a customer belongs on that screen.
import { beforeAll, describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import { InboxPage } from '@/pages/InboxPage';
import { renderScreen } from '@/test/render-screen';

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

const known = {
  id: 501,
  customer_number: '+919876543210',
  last_message_at: '2026-12-19T12:00:00Z',
  assigned_user_id: null,
  assigned_user_name: null,
  contact_id: 7,
  contact_name: 'Priya Raman',
};

const stranger = {
  id: 502,
  customer_number: '+919000000001',
  last_message_at: '2026-12-19T11:00:00Z',
  assigned_user_id: null,
  assigned_user_name: null,
  contact_id: null,
  contact_name: null,
};

// Only the thread list is overridden; every other answer comes from the
// captured fixtures, so the screen is the real screen.
const serveThreads = (threads: unknown[]) => [['/inbox/conversations', threads]] as Array<[string, unknown]>;

describe('the thread header', () => {
  it('names the contact and opens their record', async () => {
    renderScreen(<InboxPage />, '/inbox?thread=501', serveThreads([known]));

    const name = await screen.findByRole('link', { name: 'Priya Raman' });
    expect(name.getAttribute('href')).toBe('/contacts?contact=7');
    // The number is still there, as the second line, not as the heading.
    expect(screen.getAllByText('+919876543210').length).toBeGreaterThan(0);
  });

  it('says a number nobody owns is unknown, and offers to add them', async () => {
    renderScreen(<InboxPage />, '/inbox?thread=502', serveThreads([stranger]));

    // Both the header and the row say it: a bare number in the list read as a
    // name the product had, while the row beside it said "Unknown number".
    await waitFor(() => expect(screen.getAllByText('Unknown number').length).toBeGreaterThanOrEqual(2));
    const add = await screen.findByRole('link', { name: /add as contact/i });
    expect(add.getAttribute('href')).toBe('/contacts?phone=%2B919000000001');
  });
});
