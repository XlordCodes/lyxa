import { useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { toast } from 'sonner';
import { LeadCreate } from '@/types/crm';
import { errorMessage } from '@/lib/pagination';

export function useBulkImportLeads() {
    const queryClient = useQueryClient();

    return useMutation<
        { status: string; imported_count: number; duplicates_skipped: number; received: number },
        Error,
        { leads: LeadCreate[] }
    >({
        mutationFn: async (payload) => {
            const response = await api.post('/leads/bulk-import', payload, { timeout: 120000 });
            return response.data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            // Say what actually happened: a duplicate is not an import.
            const imported = data.imported_count;
            const skipped = data.duplicates_skipped ?? 0;
            if (skipped > 0) {
                toast.success(
                    `Imported ${imported} ${imported === 1 ? 'lead' : 'leads'}, skipped ${skipped} already in this workspace`,
                );
            } else {
                toast.success(`Imported ${imported} ${imported === 1 ? 'lead' : 'leads'}`);
            }
        },
        onError: (err) => {
            // The server's sentence, not axios's. An import refused for a reason
            // the person can fix is only useful if the reason is on screen.
            toast.error(errorMessage(err));
        }
    });
}
