import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** One connected mailbox, as the API describes it: never a token. */
export interface Mailbox {
    id: number;
    provider: string;
    address: string;
    scopes?: string | null;
    status: string;
    last_synced_at?: string | null;
    expires_at?: string | null;
    last_error?: string | null;
    created_at?: string | null;
}

/** What one sync did, in counts. */
export interface SyncCounts {
    created: number;
    skipped: number;
    unmatched: number;
}

/** The mailboxes this workspace reads. */
export function useMailboxes() {
    return useQuery({
        queryKey: ['mailboxes'],
        queryFn: async () => (await api.get('/mailboxes')).data as Mailbox[],
    });
}

/**
 * Start a provider sign-in and send the person to it.
 *
 * The API hands back where to go; the browser leaves for it. The callback comes
 * back to the API, not here, so this screen only has to start the trip.
 */
export function useStartSignIn() {
    return useMutation({
        mutationFn: async () => {
            const response = await api.post('/mailboxes/outlook/authorize');
            return response.data as { authorize_url: string };
        },
        onSuccess: ({ authorize_url }) => {
            window.location.assign(authorize_url);
        },
    });
}

/** Read the mailbox now and put what is new on the timeline. */
export function useSyncMailbox() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: number) => {
            const response = await api.post(`/mailboxes/${id}/sync`);
            return response.data as SyncCounts;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['mailboxes'] });
        },
    });
}

/** Stop reading a mailbox. The threads already filed stay filed. */
export function useDisconnectMailbox() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: number) => {
            const response = await api.delete(`/mailboxes/${id}`);
            return response.data as { status: string };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['mailboxes'] });
        },
    });
}
