// The contact drawer shows the workspace's own fields with this contact's values.
//
// The class this guards: a value saved under a key nobody defined being offered
// back as if it were a field. Only defined fields appear, so a guess somebody
// typed once does not become part of the record's shape.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import { ContactCustomFields } from '@/components/contacts/ContactCustomFields';
import { renderScreen } from '@/test/render-screen';

const fields = [
    {
        id: 1,
        entity: 'contact',
        key: 'budget',
        label: 'Budget',
        field_type: 'number',
        options: null,
        required: false,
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
    return { data: {}, status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the contact custom fields', () => {
    it('shows a defined field with the value this contact carries', async () => {
        renderScreen(
            <ContactCustomFields contactId={7} values={{ budget: 50000 }} />,
            '/contacts',
            [],
            serve,
        );

        await waitFor(() => {
            expect(screen.getByText('Budget')).toBeTruthy();
        });
        const input = screen.getByLabelText('Budget') as HTMLInputElement;
        expect(input.value).toBe('50000');
    });

    it('does not offer a value under a key nobody defined', async () => {
        renderScreen(
            <ContactCustomFields contactId={7} values={{ favourite_colour: 'green' }} />,
            '/contacts',
            [],
            serve,
        );

        await waitFor(() => {
            expect(screen.getByText('Tier')).toBeTruthy();
        });
        expect(screen.queryByText('favourite_colour')).toBeNull();
        expect(screen.queryByText('green')).toBeNull();
    });
});
