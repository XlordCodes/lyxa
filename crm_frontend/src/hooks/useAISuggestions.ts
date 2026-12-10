import { useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { AISuggestion } from '@/types/chat';

export function useAISuggestions() {
    return useMutation<AISuggestion[], Error, number>({
        mutationFn: async (conversationId: number): Promise<AISuggestion[]> => {
            // The router is mounted at /ai, so /replies/{id} was a 404 dressed as
            // an empty suggestion list.
            const response = await api.post<AISuggestion[]>(`/ai/replies/${conversationId}`);
            return response.data || [];
        },
        // The caller reports the outcome inline, next to the button that was
        // pressed. A toast saying "AI suggestions generated" when the list came
        // back empty was a claim the screen could not back up.
    });
}
