/**
 * Voiding an invoice from the screen reaches the route that voids it.
 *
 * The class this guards: a capability the server has and no screen can reach.
 * Voiding existed as an endpoint only, so correcting an issued invoice meant
 * calling the API by hand. A test that only found the menu item would pass on a
 * screen that opens a dialog and posts nothing, so this asserts the request -
 * the route, and the reason that goes on the row.
 */
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import api from '@/lib/api';
import { Finance } from '@/pages/Finance';
import { renderScreen } from '@/test/render-screen';

// jsdom has no pointer capture, and the menu trigger asks for it before it
// opens. Without these three stubs the menu never renders and a test that only
// looked for the item would fail for a reason that has nothing to do with the
// screen.
beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

describe('voiding an invoice', () => {
  it('posts the reason to the invoice it was opened from', async () => {
    const post = vi.spyOn(api, 'post');
    renderScreen(<Finance />, '/finance');
    await screen.findByText(/INVOICE ID/i);

    const menus = await screen.findAllByRole('button', { name: /^Actions for invoice/ });
    const user = userEvent.setup();
    await user.pointer({ keys: '[MouseLeft]', target: menus[0] });

    const item = await screen.findByRole('menuitem', { name: /Void invoice/ });
    fireEvent.click(item);

    const reason = await screen.findByLabelText('Why');
    fireEvent.change(reason, { target: { value: 'Wrong buyer on the order' } });

    // The dialog's own button, not the menu item that opened it.
    const confirm = screen
      .getAllByRole('button', { name: 'Void invoice' })
      .find((button) => button.getAttribute('role') !== 'menuitem');
    if (!confirm) throw new Error('the dialog has no confirm button');
    fireEvent.click(confirm);

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[post.mock.calls.length - 1] as [string, { reason: string }];
    expect(url).toBe('/finance/invoices/41/void');
    expect(body).toEqual({ reason: 'Wrong buyer on the order' });
  });
});
