import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { DealOut } from '@/types/crm';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedDeals {
    items: DealOut[];
    total: number;
}

export function useDeals(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['deals', page, pageSize],
        queryFn: async (): Promise<PagedDeals> => {
            const response = await api.get<DealOut[]>(`/deals/?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
        gcTime: 1000 * 60 * 15,
    });
}
