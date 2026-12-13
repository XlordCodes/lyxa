import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { InvoiceResponse } from '@/types/finance';

/** One invoice, with its lines and payments, for a screen that prints it. */
export function useInvoice(invoiceId: number | null) {
    return useQuery<InvoiceResponse>({
        queryKey: ['invoice', invoiceId],
        queryFn: async (): Promise<InvoiceResponse> => {
            const response = await api.get<InvoiceResponse>(`/finance/invoices/${invoiceId}`);
            return response.data;
        },
        enabled: invoiceId !== null,
        staleTime: 30_000,
    });
}
