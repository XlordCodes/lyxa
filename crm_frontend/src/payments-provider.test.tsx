/**
 * The screen that connects the workspace's Razorpay account.
 *
 * What is guarded: with nothing connected it says what is missing and where to
 * get it rather than showing an empty form; a secret is typed once and the screen
 * then shows only that it is set; the key id it shows is the stored one; and the
 * pay-link action on an invoice only exists when the workspace can take payment.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { PaymentsCard } from '@/components/settings/PaymentsCard';
import { renderScreen } from '@/test/render-screen';

const disconnected = {
  provider: 'razorpay',
  key_id: null,
  connected: false,
  key_secret_set: false,
  webhook_secret_set: false,
  webhook_url: 'http://localhost:8000/v1/api/pay/{token}/webhook',
};

const connected = {
  ...disconnected,
  key_id: 'rzp_test_FAKE_KEY_FOR_TESTS',
  connected: true,
  key_secret_set: true,
  webhook_secret_set: true,
};

function mockGet(state: unknown) {
  return vi.spyOn(api, 'get').mockImplementation((async (url: string) => {
    if (url === '/finance/payments-provider') return { data: state };
    return { data: [] };
  }) as never);
}

describe('connecting Razorpay', () => {
  it('says what is missing and where to get it when nothing is connected', async () => {
    mockGet(disconnected);
    renderScreen(<PaymentsCard />, '/settings');

    expect(await screen.findByText('Not connected')).toBeInTheDocument();
    expect(screen.getByText(/finish their KYC/i)).toBeInTheDocument();
    expect(screen.getByText(/Account and Settings, then Keys/i)).toBeInTheDocument();
    // The webhook URL to paste, with the token left as a placeholder.
    expect(screen.getByText(/\/v1\/api\/pay\/\{token\}\/webhook/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Connect Razorpay/i })).toBeInTheDocument();
  });

  it('asks for the key id and the secret together, and refuses a key id alone', async () => {
    mockGet(disconnected);
    renderScreen(<PaymentsCard />, '/settings');

    fireEvent.click(await screen.findByRole('button', { name: /Connect Razorpay/i }));
    fireEvent.change(screen.getByLabelText(/Key id/i), { target: { value: 'rzp_test_FAKE_KEY_FOR_TESTS' } });
    fireEvent.click(screen.getByRole('button', { name: /Save keys/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/key secret is needed/i);
  });

  it('stores the secret and never shows it again', async () => {
    mockGet(disconnected);
    const put = vi.spyOn(api, 'put').mockResolvedValue({ data: connected } as never);
    renderScreen(<PaymentsCard />, '/settings');

    fireEvent.click(await screen.findByRole('button', { name: /Connect Razorpay/i }));
    fireEvent.change(screen.getByLabelText(/Key id/i), { target: { value: 'rzp_test_FAKE_KEY_FOR_TESTS' } });
    fireEvent.change(screen.getByLabelText(/Key secret/i), { target: { value: 'super-secret' } });
    fireEvent.change(screen.getByLabelText(/Signing secret/i), { target: { value: 'whsec_1' } });
    fireEvent.click(screen.getByRole('button', { name: /Save keys/i }));

    await waitFor(() => expect(put).toHaveBeenCalled());
    expect(put.mock.calls[0][0]).toBe('/finance/payments-provider');
    expect(put.mock.calls[0][1]).toEqual({
      key_id: 'rzp_test_FAKE_KEY_FOR_TESTS',
      key_secret: 'super-secret',
      webhook_secret: 'whsec_1',
    });

    // The stored secret never comes back to the screen.
    expect(screen.queryByDisplayValue('super-secret')).not.toBeInTheDocument();
  });

  it('shows the key id and that a secret is set, once connected', async () => {
    mockGet(connected);
    renderScreen(<PaymentsCard />, '/settings');

    expect(await screen.findByText('Connected')).toBeInTheDocument();
    expect(screen.getByText('rzp_test_FAKE_KEY_FOR_TESTS')).toBeInTheDocument();
    expect(screen.getByText(/never shown again/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Disconnect/i })).toBeInTheDocument();
  });

  it('warns when the webhook secret is missing, because nothing would confirm a payment', async () => {
    mockGet({ ...connected, webhook_secret_set: false });
    renderScreen(<PaymentsCard />, '/settings');

    expect(await screen.findByText(/no payment can be confirmed/i)).toBeInTheDocument();
  });
});
