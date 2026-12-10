import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { ProductResponse } from '@/types/inventory';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedProducts {
    items: ProductResponse[];
    total: number;
}

export function useProducts(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['products', page, pageSize],
        queryFn: async (): Promise<PagedProducts> => {
            const response = await api.get<ProductResponse[]>(`/inventory/products?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
    });
}
