// The field editor shows what each field holds, and what a select will accept.
//
// The class this guards: a definition list that shows only labels. A person then
// cannot tell a select from a text box, or see which choices a select will accept,
// which is the whole reason the definition exists.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import CustomFields from '@/pages/CustomFields';
import { renderScreen } from '@/test/render-screen';

const fields = [
    {
        id: 1,
        entity: 'contact',
        key: 'budget',
        label: 'Budget',
        field_type: 'number',
        options: null,
        required: true,
        position: 0,
    },
    {
        id: 2,
        entity: 'contact',
        key: 'tier',
        label: 'Tier',
        field_type: 'select',
        options: ['gold', 'silver'],
        required: false,
        position: 1,
    },
];

const serve = (async (config: { url?: string }) => {
    const url = config.url ?? '';
    if (url.startsWith('/custom-fields')) {
        return { data: fields, status: 200, statusText: 'OK', headers: {}, config } as never;
    }
    return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the custom fields page', () => {
    it('says what each field holds and which choices a select takes', async () => {
        renderScreen(<CustomFields />, '/custom-fields', [], serve);

        await waitFor(() => {
            expect(screen.getByText('Budget (required)')).toBeTruthy();
        });
        expect(screen.getByText('budget · number')).toBeTruthy();
        expect(screen.getByText('tier · select · gold, silver')).toBeTruthy();
    });

    it('offers to remove a field', async () => {
        renderScreen(<CustomFields />, '/custom-fields', [], serve);

        await waitFor(() => {
            expect(screen.getByText('Tier')).toBeTruthy();
        });
        const buttons = screen.getAllByRole('button', { name: /Remove the .* field/i });
        expect(buttons).toHaveLength(2);
    });
});
