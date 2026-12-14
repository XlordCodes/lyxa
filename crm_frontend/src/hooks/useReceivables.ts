import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export type ReceivableRow = {
    contact_id: number;
    contact_name: string | null;
    phone: string | null;
    currency: string;
    outstanding: string;
    invoice_count: number;
    oldest_days: number;
};

export type ReceivableTotal = { currency: string; outstanding: string };

export type ReceivablesBoard = {
    rows: ReceivableRow[];
    totals: ReceivableTotal[];
    as_of: string;
};

/**
 * What is owed, computed by the server on every read.
 *
 * Nothing is cached here either: a stale total is worse than a slow one on the
 * screen a business uses to decide who to call.
 */
export function useReceivables() {
    return useQuery({
        queryKey: ['finance', 'receivables'],
        queryFn: async (): Promise<ReceivablesBoard> => {
            const response = await api.get('/finance/receivables');
            return response.data;
        },
        staleTime: 0,
        refetchOnWindowFocus: true,
    });
}
