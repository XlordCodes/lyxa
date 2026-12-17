/**
 * Discarding a draft from the screen reaches the route that deletes it.
 *
 * The class this guards: a row the product can create and cannot remove. A draft
 * made by mistake had no exit at all - DELETE was 405 and void refused it - so
 * the only way out was a row that stayed in the register forever. The action has
 * to be reachable, it has to ask for the password, and it must not be offered on
 * an issued invoice, which is a financial record.
 */
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import api from '@/lib/api';
import { Finance } from '@/pages/Finance';
import { renderScreen } from '@/test/render-screen';

// The password prompt is a global dialog mounted by the app shell, not by this
// screen, so the answer is stubbed here and the assertion is on the header the
// request actually carries.
vi.mock('@/lib/confirm-password', async () => {
  const actual = await vi.importActual<typeof import('@/lib/confirm-password')>('@/lib/confirm-password');
  return { ...actual, askForPassword: vi.fn(async () => 'SecurePass123!') };
});

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

describe('discarding a draft invoice', () => {
  it('deletes the draft with the password in the header', async () => {
    const del = vi.spyOn(api, 'delete');
    renderScreen(<Finance />, '/finance');
    await screen.findByText(/INVOICE ID/i);

    const user = userEvent.setup();
    // Fixture invoice 2 is a draft with no number, so the menu is labelled with
    // its id.
    const trigger = await screen.findByRole('button', { name: 'Actions for invoice 2' });
    await user.pointer({ keys: '[MouseLeft]', target: trigger });

    const item = await screen.findByRole('menuitem', { name: /Discard draft/ });
    fireEvent.click(item);

    // The dialog says it cannot be recovered, not just that it will be removed.
    await screen.findByText(/cannot be recovered/i);

    const confirm = await screen.findByRole('button', { name: 'Throw it away' });
    fireEvent.click(confirm);

    await waitFor(() => expect(del).toHaveBeenCalled());
    const [url, config] = del.mock.calls[del.mock.calls.length - 1] as [
      string,
      { headers: Record<string, string> },
    ];
    expect(url).toBe('/finance/invoices/2');
    expect(config.headers['X-Confirm-Password']).toBe('SecurePass123!');
  });

  it('is not offered on an issued invoice', async () => {
    renderScreen(<Finance />, '/finance');
    await screen.findByText(/INVOICE ID/i);

    const user = userEvent.setup();
    const trigger = await screen.findByRole('button', { name: 'Actions for invoice INV/2026-27/0008' });
    await user.pointer({ keys: '[MouseLeft]', target: trigger });

    // The issued row's menu opens and carries its own actions...
    await screen.findByRole('menuitem', { name: /Void invoice/ });
    // ...and no discard, because an issued invoice is voided, never deleted.
    expect(screen.queryByRole('menuitem', { name: /Discard draft/ })).toBeNull();
  });
});
