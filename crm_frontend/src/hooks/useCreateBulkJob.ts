import { errorMessage } from '@/lib/pagination'
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';
import { BulkJobCreate, BulkJobResponse } from '@/types/campaigns';

function extractErrorMessage(error: unknown): string {
    // The shared reader: it knows the app's error envelope, the field list a 422
    // carries, and the difference between a timeout and a refusal.
    return errorMessage(error) || 'Unexpected error';
}

export function useCreateBulkJob() {
    const queryClient = useQueryClient();

    return useMutation<BulkJobResponse, Error, BulkJobCreate>({
        mutationFn: async (data: BulkJobCreate): Promise<BulkJobResponse> => {
            const response = await api.post<BulkJobResponse>('/bulk/jobs', data);
            return response.data;
        },

        onError: (error) => {
            toast.error(extractErrorMessage(error));
        },

        onSuccess: () => {
            toast.success('Campaign created');
        },

        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['bulk-jobs'] });
        },
    });
}
