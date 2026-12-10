import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { ContactOut } from '@/types/crm';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedContacts {
    items: ContactOut[];
    total: number;
}

export function useContacts(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['contacts', page, pageSize],
        queryFn: async (): Promise<PagedContacts> => {
            const response = await api.get<ContactOut[]>(`/contacts?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        // Keep the previous page on screen while the next one loads, so paging
        // never flashes an empty table.
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
        gcTime: 1000 * 60 * 15,
    });
}
