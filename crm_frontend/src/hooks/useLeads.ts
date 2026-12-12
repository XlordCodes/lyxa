import { keepPreviousData, useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { LeadOut } from '@/types/crm';
import { DEFAULT_PAGE_SIZE, readTotal } from '@/lib/pagination';
import { toast } from 'sonner';
import { passwordHeaders } from '@/lib/confirm-password'

export interface PagedLeads {
    items: LeadOut[];
    total: number;
}

export function useLeads(
    page = 1,
    pageSize = DEFAULT_PAGE_SIZE,
    statuses?: string[],
    ownerId?: number,
    createdAfter?: string
) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['leads', page, pageSize, statuses, ownerId, createdAfter],
        queryFn: async (): Promise<PagedLeads> => {
            const params = new URLSearchParams({ skip: skip.toString(), limit: pageSize.toString() });
            if (statuses && statuses.length > 0) {
                statuses.forEach(status => params.append('statuses', status));
            }
            if (ownerId !== undefined) {
                params.append('owner_id', ownerId.toString());
            }
            if (createdAfter) {
                params.append('created_after', createdAfter);
            }
            const response = await api.get<LeadOut[]>(`/leads/?${params.toString()}`);
            const items = response.data || [];
            return { items, total: readTotal(response.headers, items.length) };
        },
        placeholderData: keepPreviousData,
        staleTime: 1000 * 60 * 2,
        gcTime: 1000 * 60 * 10,
    });
}

export function useBulkDeleteLeads() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ leadIds, password }: { leadIds: number[]; password: string }) => {
            const response = await api.post(
                '/leads/bulk-delete',
                { lead_ids: leadIds },
                { headers: passwordHeaders(password) },
            );
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            toast.success('Leads deleted successfully');
        },
        onError: () => {
            toast.error('Failed to delete leads');
        }
    });
}

export function useBulkUpdateLeads() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (data: { leadIds: number[], updates: Partial<LeadOut> }) => {
            const response = await api.patch('/leads/bulk-update', { lead_ids: data.leadIds, updates: data.updates }, { timeout: 60000 });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            toast.success('Leads updated successfully');
        },
        onError: () => {
            toast.error('Failed to update leads');
        }
    });
}
