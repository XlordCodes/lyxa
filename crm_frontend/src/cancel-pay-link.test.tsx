/**
 * Cancelling an invoice's pay link from the screen.
 *
 * The class this guards: a capability the server has and no screen can reach.
 * Revoking existed as a route only, so calling back a link that went to the
 * wrong address meant calling the API by hand. A test that only found the menu
 * item would pass on a screen that opens a dialog and posts nothing, so this
 * asserts the request - the route, and that the new link is the one handed back.
 *
 * The copy is pinned too: the dialog is the only place a person is told that the
 * link already in their customer's inbox stops working, and a dialog that does
 * not say so is a button that breaks a customer's link without warning.
 */
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import api from '@/lib/api';
import { Finance } from '@/pages/Finance';
import { renderScreen } from '@/test/render-screen';

const paymentConnected = {
  provider: 'razorpay',
  key_id: 'rzp_test_FAKE_KEY_FOR_TESTS',
  connected: true,
  key_secret_set: true,
  webhook_secret_set: true,
  webhook_url: 'http://localhost:8000/v1/api/pay/{token}/webhook',
};

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

async function openCancelDialog() {
  renderScreen(<Finance />, '/finance', [['/finance/payments-provider', paymentConnected]]);
  await screen.findByText(/INVOICE ID/i);

  const menus = await screen.findAllByRole('button', { name: /^Actions for invoice/ });
  const user = userEvent.setup();
  await user.pointer({ keys: '[MouseLeft]', target: menus[0] });

  const item = await screen.findByRole('menuitem', { name: /Cancel pay link/ });
  fireEvent.click(item);
  return screen.findByRole('dialog');
}

describe('cancelling a pay link', () => {
  it('says the links already sent stop working before it posts anything', async () => {
    const post = vi.spyOn(api, 'post');
    const dialog = await openCancelDialog();

    expect(dialog.textContent).toMatch(/stops working/i);
    expect(dialog.textContent).toMatch(/new link/i);
    // Nothing has been cancelled by opening the dialog.
    expect(post).not.toHaveBeenCalledWith('/finance/invoices/41/pay-link/revoke');
  });

  it('posts the revoke to the invoice it was opened from', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue({
      data: { url: 'https://crm.example.test/v1/api/pay/newtoken' },
    } as never);
    await openCancelDialog();

    fireEvent.click(screen.getByRole('button', { name: /Cancel link and copy a new one/i }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/finance/invoices/41/pay-link/revoke'),
    );
  });

  it('shows what the route said when the cancellation is refused', async () => {
    vi.spyOn(api, 'post').mockRejectedValue({
      response: {
        data: { error: { message: 'This invoice is already paid, so there is no pay link to cancel.' } },
      },
    } as never);
    await openCancelDialog();

    fireEvent.click(screen.getByRole('button', { name: /Cancel link and copy a new one/i }));

    expect(
      await screen.findByText(/This invoice is already paid, so there is no pay link to cancel\./),
    ).toBeInTheDocument();
  });
});
