import { beforeAll } from 'vitest';
/**
 * A template can be sent from the conversation it belongs to.
 *
 * What this guards: templates could be created, submitted and synced and then
 * never sent - Settings made a promise the product did not keep, and WhatsApp is
 * the channel this product exists for. The test asserts the request, because a
 * screen that opens a picker and posts nothing looks identical to one that works.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { SendTemplateDialog } from '@/components/inbox/SendTemplateDialog';
import { renderScreen } from '@/test/render-screen';

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.releasePointerCapture = () => {};
  Element.prototype.scrollIntoView = () => {};
});

describe('sending a template', () => {
  it('posts the approved template and the purpose to the conversation number', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: [
        { id: 4, name: 'order_update', language: 'en', status: 'APPROVED', category: 'UTILITY', components: [] },
        { id: 5, name: 'draft_one', language: 'en', status: 'PENDING', category: 'UTILITY', components: [] },
      ],
    } as never);
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: {} } as never);

    renderScreen(<SendTemplateDialog to="919000000007" open onOpenChange={() => {}} />, '/inbox');

    fireEvent.click(await screen.findByRole('combobox', { name: /Template/i }));
    const option = await screen.findByRole('option', { name: /order_update/ });
    fireEvent.click(option);

    fireEvent.click(screen.getByRole('button', { name: 'Send template' }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/whatsapp/send-template');
    expect(body).toMatchObject({ to: '919000000007', template_name: 'order_update', purpose: 'service' });
  });
});
