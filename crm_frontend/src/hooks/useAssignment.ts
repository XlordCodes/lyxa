import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** Which threads the list is showing. */
export type AssignFilter = 'all' | 'unassigned' | 'me';

export type AssignedConversation = {
    id: number;
    customer_number: string | null;
    last_message_at: string | null;
    assigned_user_id: number | null;
    assigned_user_name: string | null;
    /** The contact this number belongs to here, when one does. */
    contact_id: number | null;
    contact_name: string | null;
};

export type Assignee = {
    id: number;
    name: string | null;
    email: string;
    role: string | null;
};

/**
 * The threads, filtered by owner. The server decides who counts as unassigned
 * or mine, so the list cannot drift from the rule.
 */
export function useAssignedConversations(filter: AssignFilter) {
    return useQuery({
        queryKey: ['conversations', 'assigned', filter],
        queryFn: async (): Promise<AssignedConversation[]> => {
            const query = filter === 'all' ? '' : `?assigned=${filter}`;
            const response = await api.get(`/inbox/conversations${query}`);
            return response.data || [];
        },
        staleTime: 1000 * 30,
    });
}

/** The people a thread can be given to. A viewer is not among them. */
export function useAssignees(enabled = true) {
    return useQuery({
        queryKey: ['inbox', 'assignees'],
        queryFn: async (): Promise<Assignee[]> => {
            const response = await api.get('/inbox/assignees');
            return response.data || [];
        },
        staleTime: 1000 * 60 * 5,
        enabled,
    });
}

export function useAssignConversation() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ conversationId, userId }: { conversationId: number; userId: number | null }) => {
            const response = await api.post(`/inbox/conversations/${conversationId}/assign`, { user_id: userId });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['conversations'] });
        },
    });
}
