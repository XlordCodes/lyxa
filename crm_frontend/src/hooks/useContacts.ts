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
    tagId: number | null = null,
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
    // A label narrows the list on the server for the same reason the search does:
    // filtering the loaded page answers "the matches among the first 25", which
    // reads as "the matches".
    const tag = tagId ? `&tag_id=${tagId}` : '';
    return useQuery({
        queryKey: ['contacts', page, pageSize, q, sort.id, sort.desc, tagId ?? null],
        queryFn: async (): Promise<PagedContacts> => {
            const response = await api.get<ContactOut[]>(
                `/contacts?skip=${skip}&limit=${pageSize}${query}${order}${tag}`,
            );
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
