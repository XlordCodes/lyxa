import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { InvoiceResponse } from '@/types/finance';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedInvoices {
    items: InvoiceResponse[];
    total: number;
}

export function useInvoices(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['invoices', page, pageSize],
        queryFn: async (): Promise<PagedInvoices> => {
            const response = await api.get<InvoiceResponse[]>(`/finance/invoices?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
    });
}
