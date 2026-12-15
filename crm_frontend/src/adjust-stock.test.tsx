/**
 * Adjusting stock from the screen reaches the route that moves it.
 *
 * The class this guards: a capability the server has and no screen can reach.
 * adjust_stock has always written the audit entry and raised the low-stock
 * event; nothing in the product could ask it to. A test that only found the
 * button would pass on a screen that opens a dialog and posts nothing, so this
 * asserts the request: the route, the signed quantity and the reason.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { Inventory } from '@/pages/Inventory';
import { renderScreen } from '@/test/render-screen';

describe('adjusting stock', () => {
  it('posts the signed quantity and the reason to the product it was opened from', async () => {
    const post = vi.spyOn(api, 'post');
    renderScreen(<Inventory />, '/inventory');

    const open = await screen.findByRole('button', { name: /^Adjust stock for / });
    fireEvent.click(open);

    fireEvent.change(await screen.findByLabelText('Quantity'), { target: { value: '5' } });
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'restock from PO-500' } });
    fireEvent.change(screen.getByLabelText('Reference (optional)'), { target: { value: 'PO-500' } });

    const confirm = screen
      .getAllByRole('button', { name: 'Adjust stock' })
      .find((button) => button.textContent === 'Adjust stock');
    if (!confirm) throw new Error('the dialog has no confirm button');
    fireEvent.click(confirm);

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[post.mock.calls.length - 1] as [
      string,
      { qty: number; reason: string; reference_id?: string },
    ];
    expect(url).toBe('/inventory/products/13/adjust');
    expect(body).toEqual({ qty: 5, reason: 'restock from PO-500', reference_id: 'PO-500' });
  });
});
