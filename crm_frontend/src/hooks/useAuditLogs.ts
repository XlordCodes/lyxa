import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { AuditLogOut } from '@/types/audit';

/**
 * The workspace's own audit trail, newest first.
 *
 * The endpoint answers with a plain array and no total, so the page asks for a
 * window and grows it rather than pretending to know how many rows exist. The
 * screen says "the most recent N changes" instead of a count it does not have.
 */
export function useAuditLogs(params: { entity?: string; limit: number }) {
    return useQuery({
        queryKey: ['audit', 'logs', params.entity ?? 'all', params.limit],
        queryFn: async (): Promise<AuditLogOut[]> => {
            const response = await api.get<AuditLogOut[]>('/audit/logs', {
                params: {
                    limit: params.limit,
                    ...(params.entity ? { entity: params.entity } : {}),
                },
            });
            return response.data;
        },
        // The trail is a record, not a live feed: a change made a second ago is
        // not worth a polling loop, and the screen refetches on its own filters.
        staleTime: 30_000,
    });
}
