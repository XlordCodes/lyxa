// The duplicates page says why a pair is on the list, and merges the one you keep.
//
// The class this guards: a screen that shows two records side by side without
// saying what made them a candidate. A person then has to work out the reason by
// comparing two phone numbers, which is the work the page exists to remove.
//
// The second class: a destructive action one click away from two buttons that
// look the same. A merge has no undo, so the click that folds a record has to be
// a click somebody meant: the button opens a dialog naming both records, and only
// the dialog's own button merges.
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import api from '@/lib/api';
import Duplicates from '@/pages/Duplicates';
import { renderScreen } from '@/test/render-screen';

const pair = {
    keep: { id: 1, name: 'Meera Textiles', phone: '+919876543210', email: null, domain: null },
    other: { id: 2, name: 'Meera Textiles (old)', phone: '098765 43210', email: null, domain: null },
    reasons: ['Same phone number: +919876543210.'],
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
            expect(screen.getByText('Same phone number: +919876543210.')).toBeTruthy();
        });
        expect(screen.getByText('Meera Textiles')).toBeTruthy();
        expect(screen.getByText('Meera Textiles (old)')).toBeTruthy();
    });

    it('offers to keep either one', async () => {
        renderScreen(<Duplicates />, '/duplicates', [], serve);

        await waitFor(() => {
            expect(screen.getByText('Same phone number: +919876543210.')).toBeTruthy();
        });
        const buttons = screen.getAllByRole('button', { name: /Keep .* and merge/i });
        expect(buttons).toHaveLength(2);
        expect(buttons[0].getAttribute('aria-label')).toMatch(/Keep Meera Textiles and merge/);
    });

    it('does not merge until the dialog is confirmed', async () => {
        const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { moved: {} } } as never);
        renderScreen(<Duplicates />, '/duplicates', [], serve);

        const buttons = await screen.findAllByRole('button', { name: /Keep .* and merge/i });
        fireEvent.click(buttons[1]);

        const dialog = await screen.findByRole('dialog');
        // The button under a card keeps that card, so the second button keeps the
        // old record and folds the live one into it. The dialog has to say that,
        // not the other way round.
        expect(dialog.textContent).toContain('Fold Meera Textiles into Meera Textiles (old)?');
        expect(dialog.textContent).toContain('cannot be undone');
        expect(post).not.toHaveBeenCalled();

        fireEvent.click(within(dialog).getByRole('button', { name: 'Merge into Meera Textiles (old)' }));
        await waitFor(() => {
            expect(post).toHaveBeenCalledTimes(1);
        });
        const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
        expect(url).toBe('/contacts/merge');
        expect(body).toEqual({ keep_id: 2, merge_id: 1 });
    });

    it('closes the dialog without merging when told to keep both', async () => {
        const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { moved: {} } } as never);
        renderScreen(<Duplicates />, '/duplicates', [], serve);

        const buttons = await screen.findAllByRole('button', { name: /Keep .* and merge/i });
        fireEvent.click(buttons[0]);
        const dialog = await screen.findByRole('dialog');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Keep both for now' }));

        await waitFor(() => {
            expect(screen.queryByRole('dialog')).toBeNull();
        });
        expect(post).not.toHaveBeenCalled();
    });
});
