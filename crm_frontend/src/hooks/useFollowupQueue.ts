import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

export type FollowupKind = 'needs_reply' | 'owes_money' | 'waiting';

export interface FollowupRow {
    kind: FollowupKind;
    conversation_id: number;
    customer_number: string;
    contact_id: number | null;
    contact_name: string | null;
    last_message_at: string | null;
    reason: string;
    invoice_id: number | null;
    amount_due: string | null;
}

export interface FollowupQueue {
    counts: Record<FollowupKind, number>;
    lists: Record<FollowupKind, FollowupRow[]>;
}

// Short enough for the three to sit side by side in a 300px pane; the long
// names live in the tab's accessible label.
export const FOLLOWUP_LABELS: Record<FollowupKind, string> = {
    needs_reply: 'Needs reply',
    owes_money: 'Owes money',
    waiting: 'Waiting',
};

export const FOLLOWUP_LONG_LABELS: Record<FollowupKind, string> = {
    needs_reply: 'Needs a reply today',
    owes_money: 'Owes money',
    waiting: 'Waiting on them',
};

export function useFollowupQueue() {
    return useQuery({
        queryKey: ['inbox', 'followups'],
        queryFn: async (): Promise<FollowupQueue> => {
            const response = await api.get<FollowupQueue>('/inbox/followups');
            return response.data;
        },
        // The queue is derived from messages and invoices that change as people
        // work, so it is refreshed rather than cached for long.
        staleTime: 1000 * 20,
    });
}

export function useDismissFollowup() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (row: { kind: FollowupKind; conversation_id: number; days?: number }) => {
            const response = await api.post('/inbox/followups/dismiss', {
                kind: row.kind,
                conversation_id: row.conversation_id,
                days: row.days ?? 7,
            });
            return response.data;
        },
        // Only the queue is refetched: dismissing changes nothing about the
        // conversation, so the thread on screen stays exactly as it was.
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['inbox', 'followups'] }),
    });
}
