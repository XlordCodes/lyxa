import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

export type SavedReply = {
    id: number;
    title: string;
    body: string;
};

/** The workspace's own canned answers. */
export function useSavedReplies() {
    return useQuery({
        queryKey: ['saved-replies'],
        queryFn: async (): Promise<SavedReply[]> => {
            const response = await api.get('/saved-replies');
            return response.data || [];
        },
        staleTime: 1000 * 60 * 5,
    });
}

export function useSaveReply() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ title, body }: { title: string; body: string }) => {
            const response = await api.post('/saved-replies', { title, body });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['saved-replies'] });
        },
    });
}
