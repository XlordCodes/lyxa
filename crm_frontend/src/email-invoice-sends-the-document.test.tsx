/**
 * "Email invoice" sends the invoice, not a template about it.
 *
 * The class this guards: a label that promises a document and a request that
 * carries none. The screen used to queue a template through /email/send-email -
 * a name, an amount and a due date, no PDF - so the customer received an email
 * saying "here is your invoice" with no invoice attached. The invoice's own
 * route renders the PDF from the row and attaches it.
 *
 * Asserting the toast would pass on a screen that queued the template and
 * reported success, so this asserts the request itself.
 */
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import api from '@/lib/api';
import { Finance } from '@/pages/Finance';
import { renderScreen } from '@/test/render-screen';

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

describe('emailing an invoice', () => {
  it('posts to the invoice route that attaches the PDF', async () => {
    const post = vi.spyOn(api, 'post');
    renderScreen(<Finance />, '/finance');
    await screen.findByText(/INVOICE ID/i);

    const menus = await screen.findAllByRole('button', { name: /^Actions for invoice/ });
    const user = userEvent.setup();
    await user.pointer({ keys: '[MouseLeft]', target: menus[0] });

    const item = await screen.findByRole('menuitem', { name: /Send via Email/i });
    fireEvent.click(item);

    const to = await screen.findByLabelText(/Recipient Email/i);
    fireEvent.change(to, { target: { value: 'buyer@example.com' } });

    const send = await screen.findByRole('button', { name: /^Send$/ });
    fireEvent.click(send);

    await waitFor(() => expect(post).toHaveBeenCalled());
    const urls = post.mock.calls.map((call) => String(call[0]));
    expect(urls).toContain('/finance/invoices/41/send-email');
    expect(urls.some((url) => url.includes('/email/send-email'))).toBe(false);
  });
});
