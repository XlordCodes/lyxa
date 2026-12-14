import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

export type SendableInvoice = {
    id: number;
    invoice_number: string | null;
    status: string | null;
    due_date: string | null;
    total_amount: string | null;
    currency: string | null;
};

/** The invoices that belong to the customer in this thread. */
export function useThreadInvoices(conversationId: number | null, enabled: boolean) {
    return useQuery({
        queryKey: ['inbox', 'thread-invoices', conversationId],
        queryFn: async (): Promise<SendableInvoice[]> => {
            const response = await api.get(`/inbox/conversations/${conversationId}/invoices`);
            return response.data || [];
        },
        enabled: enabled && conversationId !== null,
        staleTime: 1000 * 60,
    });
}

/**
 * Send one invoice into the thread.
 *
 * The send is the server's: it renders the PDF, checks consent and the open
 * window, uploads the file and records the message. The screen only asks which
 * invoice.
 */
export function useSendInvoice(conversationId: number | null) {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (invoiceId: number) => {
            const response = await api.post(`/finance/invoices/${invoiceId}/send-document`, {});
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['messages', conversationId] });
            queryClient.invalidateQueries({ queryKey: ['conversations'] });
        },
    });
}
