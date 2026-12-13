import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export interface SendAllowance {
    /** The workspace's daily cap. 0 means the deployment has no cap. */
    limit: number;
    used: number;
    remaining: number | null;
    percent_used: number | null;
    resets_in_seconds: number | null;
}

/**
 * How much of today's sending allowance is left.
 *
 * Read before a campaign is built, not after one is refused: a person should be
 * able to see the day running out while they still have a choice about it.
 * Same source as the refusal, so the bar and the sentence cannot disagree.
 */
export function useSendAllowance() {
    return useQuery<SendAllowance>({
        queryKey: ['send-allowance'],
        queryFn: async (): Promise<SendAllowance> => {
            const response = await api.get<SendAllowance>('/bulk/quota');
            return response.data;
        },
        staleTime: 30_000,
    });
}
