import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { BulkJobResponse } from '@/types/campaigns';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';

export interface PagedBulkJobs {
    items: BulkJobResponse[];
    total: number;
}

export function useBulkJobs(page = 1, pageSize = DEFAULT_PAGE_SIZE) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['bulk-jobs', page, pageSize],
        queryFn: async (): Promise<PagedBulkJobs> => {
            const response = await api.get<BulkJobResponse[]>(`/bulk/jobs?skip=${skip}&limit=${pageSize}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 2,
    });
}
