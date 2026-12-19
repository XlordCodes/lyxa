import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { DealOut } from '@/types/crm';
import { DEFAULT_PAGE_SIZE, readTotal, readTotalValue } from '@/lib/pagination';

export interface PagedDeals {
    items: DealOut[];
    total: number;
    /**
     * The value of every deal the filters match, in cents, from the server.
     * Null when the server did not answer it, so a screen can say it does not
     * know rather than adding up the page it happens to hold.
     */
    totalValueCents: number | null;
}

export interface DealScope {
    /** Only this lead's deals. */
    leadId?: number;
    /** Only the deals of this contact, read through their leads. */
    contactId?: number;
}

export function useDeals(
    page = 1,
    pageSize = DEFAULT_PAGE_SIZE,
    scope: DealScope = {},
    enabled = true,
) {
    const skip = (page - 1) * pageSize;
    // The narrowing happens on the server. Filtering a loaded page in the
    // browser answers "this lead has no deal" for a deal that exists on page
    // two, which is the kind of wrong that looks like an empty section.
    const params = new URLSearchParams({ skip: String(skip), limit: String(pageSize) });
    if (scope.leadId !== undefined) params.set('lead_id', String(scope.leadId));
    if (scope.contactId !== undefined) params.set('contact_id', String(scope.contactId));

    return useQuery({
        queryKey: ['deals', page, pageSize, scope.leadId ?? null, scope.contactId ?? null],
        queryFn: async (): Promise<PagedDeals> => {
            const response = await api.get<DealOut[]>(`/deals/?${params.toString()}`);
            const items = response.data || [];
            return {
                items,
                total: readTotal(response.headers, items.length),
                totalValueCents: readTotalValue(response.headers),
            };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 5,
        gcTime: 1000 * 60 * 15,
        enabled,
    });
}
