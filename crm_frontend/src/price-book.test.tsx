// The price book shows what each item costs, at what rate, and under what code.
//
// The class this guards: a list that shows names and hides the numbers. A price
// book whose rows do not say the price, the rate and the code cannot be checked
// against what a customer was quoted, which is the only reason it exists.
import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import PriceBook from '@/pages/PriceBook';
import { renderScreen } from '@/test/render-screen';

const items = [
    {
        id: 1,
        name: 'Offset printing',
        sku: 'PRINT-4C',
        unit_price: '12.50',
        tax_rate_bp: 1200,
        unit: 'SHT',
        hsn_sac: '4911',
    },
    {
        id: 2,
        name: 'Lamination',
        sku: null,
        unit_price: '1.75',
        tax_rate_bp: 1800,
        unit: null,
        hsn_sac: null,
    },
];

const serve = (async (config: { url?: string }) => {
    const url = config.url ?? '';
    if (url.startsWith('/price-book')) {
        return { data: items, status: 200, statusText: 'OK', headers: {}, config } as never;
    }
    return { data: [], status: 200, statusText: 'OK', headers: {}, config } as never;
}) as never;

describe('the price book page', () => {
    it('says the price, the rate and the code for each item', async () => {
        renderScreen(<PriceBook />, '/price-book', [], serve);

        await waitFor(() => {
            expect(screen.getByText('Offset printing')).toBeTruthy();
        });
        expect(screen.getByText('PRINT-4C · 12.50 · 1200 bp · SHT · 4911')).toBeTruthy();
        // An item with no code shows its price and rate without inventing either.
        expect(screen.getByText('1.75 · 1800 bp')).toBeTruthy();
    });

    it('offers to remove an item', async () => {
        renderScreen(<PriceBook />, '/price-book', [], serve);

        await waitFor(() => {
            expect(screen.getByText('Lamination')).toBeTruthy();
        });
        const buttons = screen.getAllByRole('button', { name: /Remove .*/i });
        expect(buttons).toHaveLength(2);
    });
});
