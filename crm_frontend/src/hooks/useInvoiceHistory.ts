import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

/** One money change, as the database recorded it. */
export interface InvoiceHistoryRow {
    id: number;
    entity: 'invoice' | 'invoice_item' | 'payment';
    entity_id: number | null;
    action: 'created' | 'updated' | 'deleted';
    changed_by: number | null;
    changed_by_name: string | null;
    changed_at: string;
    before: Record<string, unknown> | null;
    after: Record<string, unknown> | null;
}

/**
 * The trail for one invoice.
 *
 * Read from the invoice rather than from a separate audit screen: the question
 * "who changed this amount" is asked while looking at the amount.
 */
export function useInvoiceHistory(invoiceId: number | null) {
    return useQuery<InvoiceHistoryRow[]>({
        queryKey: ['invoice-history', invoiceId],
        queryFn: async (): Promise<InvoiceHistoryRow[]> => {
            const response = await api.get<InvoiceHistoryRow[]>(`/finance/invoices/${invoiceId}/history`);
            return response.data;
        },
        enabled: invoiceId !== null,
        staleTime: 10_000,
    });
}
