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
    createdAfter?: string,
    // Added last so every existing caller keeps working: the search box on the
    // Leads screen asks the server, the same way contacts does.
    search?: string,
    // A lead nobody owns is a real state, not a gap: a form submission in a
    // workspace that has the rotation off arrives unowned, and somebody has to
    // be able to find those and hand them out.
    unowned?: boolean
) {
    const skip = (page - 1) * pageSize;
    return useQuery({
        queryKey: ['leads', page, pageSize, statuses, ownerId, createdAfter, search, unowned],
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
            if (search) {
                params.append('q', search);
            }
            if (unowned) {
                params.append('unowned', 'true');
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

/*
  Converting a lead opens a deal and writes two audit rows - the lead's own and
  the deal's creation. The trail query below is how the person who clicked can
  see that, instead of it living only in a table.
*/
export function useConvertLead() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ leadId, valueCents }: { leadId: number; valueCents: number }) => {
            // The endpoint asks what the deal is worth: a deal with no value is
            // not a pipeline entry anyone can report on.
            const response = await api.post(`/leads/${leadId}/convert`, null, {
                params: { value_cents: valueCents },
            });
            return response.data as { id: number; name?: string };
        },
        onSuccess: (deal) => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            queryClient.invalidateQueries({ queryKey: ['deals'] });
            // Bottom-right, not the app's top-right default: the conversion
            // opens the trail panel on the right, and the toast was landing on
            // the panel's own header - the one line that says what the panel is.
            toast.success(`Converted to deal${deal?.id ? ` #${deal.id}` : ''}`, {
                position: 'bottom-right',
            });
        },
        onError: () => {
            toast.error('The lead could not be converted');
        },
    });
}

export interface LeadTimelineRow {
    id: number;
    action: string;
    entity: string;
    created_at: string;
    changes?: Record<string, unknown> | null;
}

export function useLeadTimeline(leadId: number | null) {
    return useQuery({
        queryKey: ['lead-timeline', leadId],
        enabled: leadId !== null,
        queryFn: async (): Promise<LeadTimelineRow[]> => {
            const response = await api.get<LeadTimelineRow[]>(`/leads/${leadId}/timeline`);
            return response.data;
        },
    });
}
