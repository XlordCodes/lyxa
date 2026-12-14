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
/** The same line the server composes when nothing is typed: number, total, due date. */
export function defaultCaption(invoice: SendableInvoice): string {
    const amount = invoice.total_amount ? formatIndianAmount(invoice.total_amount) : null;
    const head = amount ? `Invoice ${invoice.invoice_number} - ${amount}` : `Invoice ${invoice.invoice_number}`;
    if (!invoice.due_date) return head;
    const due = new Date(invoice.due_date).toLocaleDateString('en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
    });
    return `${head}, due ${due}`;
}

/** 61388.00 becomes 61,388.00, and 1234567.00 becomes 12,34,567.00. */
export function formatIndianAmount(value: string): string {
    const [whole, paise = '00'] = value.split('.');
    const negative = whole.startsWith('-');
    const digits = negative ? whole.slice(1) : whole;
    if (digits.length <= 3) return `${negative ? '-' : ''}${digits}.${paise.slice(0, 2)}`;
    const tail = digits.slice(-3);
    let head = digits.slice(0, -3);
    const groups: string[] = [];
    while (head.length > 2) {
        groups.unshift(head.slice(-2));
        head = head.slice(0, -2);
    }
    if (head) groups.unshift(head);
    return `${negative ? '-' : ''}${groups.join(',')},${tail}.${paise.slice(0, 2)}`;
}

export function useSendInvoice(conversationId: number | null) {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ invoiceId, caption }: { invoiceId: number; caption: string }) => {
            const response = await api.post(`/finance/invoices/${invoiceId}/send-document`, {
                caption: caption.trim() ? caption : undefined,
            });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['messages', conversationId] });
            queryClient.invalidateQueries({ queryKey: ['conversations'] });
        },
    });
}
