// The duplicates page says why a pair is on the list, and merges the one you keep.
//
// The class this guards: a screen that shows two records side by side without
// saying what made them a candidate. A person then has to work out the reason by
// comparing two phone numbers, which is the work the page exists to remove.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import Duplicates from '@/pages/Duplicates';
import { renderScreen } from '@/test/render-screen';

const pair = {
    keep: { id: 1, name: 'Meera Textiles', phone: '+919876543210', email: null, domain: null },
    other: { id: 2, name: 'Meera Textiles (old)', phone: '098765 43210', email: null, domain: null },
    reasons: ['the same phone number (+919876543210)'],
};

const serve = (async (config: { url?: string }) => {
    const url = config.url ?? '';
    if (url.startsWith('/contacts/duplicates')) {
        return { data: [pair], status: 200, statusText: 'OK', headers: {}, config } as never;
    }
    return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the duplicates page', () => {
    it('says why the pair is on the list', async () => {
        renderScreen(<Duplicates />, '/duplicates', [], serve);

        await waitFor(() => {
            expect(screen.getByText(/the same phone number/i)).toBeTruthy();
        });
        expect(screen.getByText('Meera Textiles')).toBeTruthy();
        expect(screen.getByText('Meera Textiles (old)')).toBeTruthy();
    });

    it('offers to keep either one', async () => {
        renderScreen(<Duplicates />, '/duplicates', [], serve);

        await waitFor(() => {
            expect(screen.getByText(/the same phone number/i)).toBeTruthy();
        });
        const buttons = screen.getAllByRole('button', { name: /Keep .* and merge/i });
        expect(buttons).toHaveLength(2);
        expect(buttons[0].getAttribute('aria-label')).toMatch(/Keep Meera Textiles and merge/);
    });
});
