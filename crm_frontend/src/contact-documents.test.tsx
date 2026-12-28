// The contact's documents are listed with a way to get each one back.
//
// The class this guards: a document that is filed but cannot be found again. A
// list of names with no download is a record that says "there is a signed order"
// and then leaves somebody hunting for it, which is worse than not filing it.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import { ContactDocuments } from '@/components/contacts/ContactDocuments';
import { renderScreen } from '@/test/render-screen';

const files = [
    {
        file_id: 11,
        filename: 'signed-order.pdf',
        mime_type: 'application/pdf',
        byte_size: 2048,
        created_at: '2026-12-20T10:00:00+00:00',
    },
    {
        file_id: 12,
        filename: 'gst-certificate.png',
        mime_type: 'image/png',
        byte_size: 900,
        created_at: '2026-12-21T10:00:00+00:00',
    },
];

const serve = (async (config: { url?: string }) => {
    const url = config.url ?? '';
    if (url.includes('/contacts/7/attachments')) {
        return { data: files, status: 200, statusText: 'OK', headers: {}, config } as never;
    }
    return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the contact documents', () => {
    it('lists each document with its size', async () => {
        renderScreen(<ContactDocuments contactId={7} />, '/contacts', [], serve);

        await waitFor(() => {
            expect(screen.getByText('signed-order.pdf')).toBeTruthy();
        });
        expect(screen.getByText('2 KB')).toBeTruthy();
        expect(screen.getByText('gst-certificate.png')).toBeTruthy();
    });

    it('offers a download for each one', async () => {
        renderScreen(<ContactDocuments contactId={7} />, '/contacts', [], serve);

        await waitFor(() => {
            expect(screen.getByText('signed-order.pdf')).toBeTruthy();
        });
        expect(screen.getByRole('button', { name: /Download signed-order.pdf/i })).toBeTruthy();
        expect(screen.getByRole('button', { name: /Remove signed-order.pdf/i })).toBeTruthy();
    });

    it('says so when there are none rather than showing nothing', async () => {
        const empty = (async (config: { url?: string }) => {
            return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
        }) as never;

        renderScreen(<ContactDocuments contactId={7} />, '/contacts', [], empty);

        await waitFor(() => {
            expect(screen.getByText(/No documents filed against this customer/i)).toBeTruthy();
        });
    });
});
