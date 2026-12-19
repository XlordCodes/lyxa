import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

/** What a column held at one moment: the shapes a money row's values take. */
export type HistoryValue = string | number | boolean | null;

/** One money change, as the database recorded it. */
export interface InvoiceHistoryRow {
    id: number;
    entity: 'invoice' | 'invoice_item' | 'payment';
    entity_id: number | null;
    action: 'created' | 'updated' | 'deleted';
    changed_by: number | null;
    changed_by_name: string | null;
    changed_at: string;
    // A snapshot of the row's columns as they were. The values are what a money
    // column holds - a number, a numeric string, a flag, or null - so the type
    // says that rather than `unknown`, which is what let every reader of it
    // treat a value as possibly an error object.
    before: Record<string, HistoryValue> | null;
    after: Record<string, HistoryValue> | null;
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
