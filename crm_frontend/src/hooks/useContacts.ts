import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { ContactOut } from '@/types/crm';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedContacts {
    items: ContactOut[];
    total: number;
}

export interface ContactSort {
    id: 'name' | 'email' | 'phone' | 'created_at';
    desc: boolean;
}

export function useContacts(
    page = 1,
    pageSize = DEFAULT_PAGE_SIZE,
    search = '',
    sort: ContactSort = { id: 'created_at', desc: true },
) {
    const skip = (page - 1) * pageSize;
    // The search goes to the server. Filtering the rows already in the browser
    // answered "no matches" for a contact sitting on page 3, which reads as
    // "this record is gone".
    const q = search.trim();
    const query = q ? `&q=${encodeURIComponent(q)}` : '';
    // The sort goes to the server too. Sorting the loaded page answered a
    // workspace question with a page answer.
    const order = `&sort=${sort.id}&order=${sort.desc ? 'desc' : 'asc'}`;
    return useQuery({
        queryKey: ['contacts', page, pageSize, q, sort.id, sort.desc],
        queryFn: async (): Promise<PagedContacts> => {
            const response = await api.get<ContactOut[]>(`/contacts?skip=${skip}&limit=${pageSize}${query}${order}`);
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
