import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** One thing the workspace sells, at one price. */
export interface PriceBookItem {
    id: number;
    name: string;
    sku?: string | null;
    unit_price: string;
    tax_rate_bp: number;
    unit?: string | null;
    hsn_sac?: string | null;
}

export interface PriceBookDraft {
    name: string;
    sku?: string | null;
    unit_price: string;
    tax_rate_bp: number;
    unit?: string | null;
    hsn_sac?: string | null;
}

/** Everything this workspace sells, by name. */
export function usePriceBook() {
    return useQuery({
        queryKey: ['price-book'],
        queryFn: async () => (await api.get('/price-book')).data as PriceBookItem[],
    });
}

/**
 * Add something the workspace sells.
 *
 * The price is sent as a string, not a number: money in this product is a decimal
 * everywhere else, and a float on the way in is a price that rounds.
 */
export function useAddPrice() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (draft: PriceBookDraft) => {
            const response = await api.post('/price-book', draft);
            return response.data as PriceBookItem;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['price-book'] });
        },
    });
}

/** Change what something costs. Quotes already written keep their own price. */
export function useChangePrice() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, draft }: { id: number; draft: PriceBookDraft }) => {
            const response = await api.patch(`/price-book/${id}`, draft);
            return response.data as PriceBookItem;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['price-book'] });
        },
    });
}

/** Stop selling something. Quotes already priced from it keep their price. */
export function useRemovePrice() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: number) => {
            const response = await api.delete(`/price-book/${id}`);
            return response.data as { status: string };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['price-book'] });
        },
    });
}
