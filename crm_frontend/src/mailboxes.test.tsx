// The mailboxes page says whether each mailbox still works.
//
// The class this guards: a connection that looks fine and is not. A mailbox whose
// grant was revoked keeps its row, so the screen has to show the provider's words
// and offer to read it again, or nobody finds out why a customer's replies stopped
// arriving.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import Mailboxes from '@/pages/Mailboxes';
import { renderScreen } from '@/test/render-screen';

const broken = {
    id: 4,
    provider: 'outlook',
    address: 'owner@example.com',
    status: 'error',
    last_error: 'The grant was revoked.',
    last_synced_at: null,
    created_at: '2026-12-27T10:00:00+00:00',
};

const serve = (async (config: { url?: string }) => {
    const url = config.url ?? '';
    if (url.startsWith('/mailboxes')) {
        return { data: [broken], status: 200, statusText: 'OK', headers: {}, config } as never;
    }
    return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the mailboxes page', () => {
    it('says why a mailbox stopped working', async () => {
        renderScreen(<Mailboxes />, '/mailboxes', [], serve);

        await waitFor(() => {
            expect(screen.getByText('owner@example.com')).toBeTruthy();
        });
        expect(screen.getByText('The grant was revoked.')).toBeTruthy();
    });

    it('offers to read the mailbox again', async () => {
        renderScreen(<Mailboxes />, '/mailboxes', [], serve);

        await waitFor(() => {
            expect(screen.getByText('owner@example.com')).toBeTruthy();
        });
        const sync = screen.getByRole('button', { name: /Read owner@example.com now/i });
        expect(sync).toBeTruthy();
    });
});
