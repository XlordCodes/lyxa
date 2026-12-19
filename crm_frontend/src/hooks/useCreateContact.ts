import { useMutation, useQueryClient } from '@tanstack/react-query';
import { DASHBOARD_KPI_QUERY_KEY } from './useDashboardKPIs';
import { toast } from 'sonner';
import api from '@/lib/api';
import { ContactCreate, ContactOut } from '@/types/crm';
import { errorMessage } from '@/lib/pagination';

function extractErrorMessage(error: unknown): string {
    // The shared reader, not a private one: it knows the app's error envelope
    // ({error: {message}}), the field list a 422 carries, and the difference
    // between a timeout and a refusal. The private copy here read only `detail`,
    // so a 400 from an envelope route surfaced as "Request failed with status
    // code 400" - axios's words instead of the server's sentence.
    return errorMessage(error);
}

interface CreateContactContext {
    previousContacts?: ContactOut[];
}

export function useCreateContact() {
    const queryClient = useQueryClient();

    return useMutation<ContactOut, Error, ContactCreate, CreateContactContext>({
        mutationFn: async (data: ContactCreate): Promise<ContactOut> => {
            const response = await api.post<ContactOut>('/contacts', data);
            return response.data;
        },

        onMutate: async (newContact: ContactCreate): Promise<CreateContactContext> => {
            // Cancel in-flight refetches to avoid overwriting our optimistic update
            await queryClient.cancelQueries({ queryKey: ['contacts'] });

            // Snapshot the current cache for rollback
            const previousContacts = queryClient.getQueryData<ContactOut[]>(['contacts', 0, 50]);

            // Optimistically prepend a placeholder record
            if (previousContacts) {
                const optimistic: ContactOut = {
                    id: -Date.now(), // temporary negative ID
                    name: newContact.name,
                    email: newContact.email ?? null,
                    phone: newContact.phone ?? null,
                    custom_fields: null,
                    tenant_id: null,
                    owner_id: 0,
                    created_at: new Date().toISOString(),
                };
                queryClient.setQueryData<ContactOut[]>(
                    ['contacts', 0, 50],
                    [optimistic, ...previousContacts]
                );
            }

            return { previousContacts };
        },

        onError: (error: Error, _variables: ContactCreate, context: CreateContactContext | undefined) => {
            // Roll back cache on failure
            if (context?.previousContacts) {
                queryClient.setQueryData(['contacts', 0, 50], context.previousContacts);
            }
            toast.error(extractErrorMessage(error));
        },

        onSuccess: () => {
            toast.success('Contact created');
            // Invalidate dashboard KPIs to reflect new contact count
            queryClient.invalidateQueries({ queryKey: DASHBOARD_KPI_QUERY_KEY });
        },

        onSettled: () => {
            // Always refetch to sync with server truth
            queryClient.invalidateQueries({ queryKey: ['contacts'] });
        },
    });
}
