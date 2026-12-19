import { useMutation, useQueryClient } from '@tanstack/react-query';
import { DASHBOARD_KPI_QUERY_KEY } from './useDashboardKPIs';
import { toast } from 'sonner';
import api from '@/lib/api';
import { LeadCreate, LeadOut } from '@/types/crm';
import { errorMessage } from '@/lib/pagination';

function extractErrorMessage(error: unknown): string {
    // The shared reader, not a private one: it knows the app's error envelope
    // ({error: {message}}), the field list a 422 carries, and the difference
    // between a timeout and a refusal. The private copy here read only `detail`,
    // so a 400 from an envelope route surfaced as "Request failed with status
    // code 400" - axios's words instead of the server's sentence.
    return errorMessage(error);
}

interface CreateLeadContext {
    previousLeads?: LeadOut[];
}

export function useCreateLead() {
    const queryClient = useQueryClient();

    return useMutation<LeadOut, Error, LeadCreate, CreateLeadContext>({
        mutationFn: async (data: LeadCreate): Promise<LeadOut> => {
            const response = await api.post<LeadOut>('/leads/', data);
            return response.data;
        },

        onMutate: async (newLead: LeadCreate): Promise<CreateLeadContext> => {
            await queryClient.cancelQueries({ queryKey: ['leads'] });

            const previousLeads = queryClient.getQueryData<LeadOut[]>(['leads', 0, 100]);

            if (previousLeads) {
                const optimistic: LeadOut = {
                    id: -Date.now(),
                    name: newLead.name,
                    email: newLead.email ?? null,
                    phone: newLead.phone ?? null,
                    status: 'new',
                    created_at: new Date().toISOString(),
                    tenant_id: 0,
                    owner_id: 0,
                };
                queryClient.setQueryData<LeadOut[]>(
                    ['leads', 0, 100],
                    [optimistic, ...previousLeads]
                );
            }

            return { previousLeads };
        },

        onError: (error: Error, _variables: LeadCreate, context: CreateLeadContext | undefined) => {
            if (context?.previousLeads) {
                queryClient.setQueryData(['leads', 0, 100], context.previousLeads);
            }
            toast.error(extractErrorMessage(error));
        },

        onSuccess: () => {
            toast.success('Lead created');
            // Invalidate dashboard KPIs to reflect new lead/deal counts
            queryClient.invalidateQueries({ queryKey: DASHBOARD_KPI_QUERY_KEY });
        },

        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            queryClient.invalidateQueries({ queryKey: ['deals'] });
        },
    });
}
