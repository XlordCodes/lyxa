import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { InvoiceResponse } from '@/types/finance';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedInvoices {
    items: InvoiceResponse[];
    total: number;
    /** Invoices the server could not serialize, so the screen can say so. */
    unreadable: number;
}

export function useInvoices(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['invoices', page, pageSize],
        queryFn: async (): Promise<PagedInvoices> => {
            const response = await api.get<InvoiceResponse[]>(`/finance/invoices?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            // A row the server could not read is left out of the array and
            // counted in this header. Saying the number is the difference
            // between a list that is short and a list that lies.
            const raw = response.headers?.['x-unreadable-count'];
            const unreadable = Number(raw ?? 0);
            return {
                items,
                total: readTotal(response.headers, items.length),
                unreadable: Number.isFinite(unreadable) ? unreadable : 0,
            };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
    });
}
