import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';
import { InvoiceCreate, InvoiceResponse } from '@/types/finance';
import { errorMessage } from '@/lib/pagination';

function extractErrorMessage(error: unknown): string {
    // The shared reader, not a private one: it knows the app's error envelope
    // ({error: {message}}), the field list a 422 carries, and the difference
    // between a timeout and a refusal. The private copy here read only `detail`,
    // so a 400 from an envelope route surfaced as "Request failed with status
    // code 400" - axios's words instead of the server's sentence.
    return errorMessage(error);
}

interface InvoiceContext {
    previousInvoices: InvoiceResponse[] | undefined;
}

export function useCreateInvoice() {
    const queryClient = useQueryClient();

    return useMutation<InvoiceResponse, Error, InvoiceCreate, InvoiceContext>({
        mutationFn: async (data: InvoiceCreate): Promise<InvoiceResponse> => {
            const response = await api.post<InvoiceResponse>('/finance/invoices', data);
            return response.data;
        },

        onMutate: async (newInvoice) => {
            await queryClient.cancelQueries({ queryKey: ['invoices'] });

            const previousInvoices = queryClient.getQueryData<InvoiceResponse[]>(['invoices', 0, 100]);

            if (previousInvoices) {
                // Calculate total to optimistically display
                const total = newInvoice.items.reduce((acc, item) => acc + (item.quantity * item.unit_price), 0);
                
                const optimistic: InvoiceResponse = {
                    id: -Date.now(),
                    tenant_id: 0,
                    contact_id: newInvoice.contact_id,
                    total_amount: total,
                    currency: newInvoice.currency || 'USD',
                    status: 'draft',
                    amount_paid: 0,
                    amount_credited: 0,
                    credit_notes: [],
                    balance: total,
                    due_date: newInvoice.due_date || null,
                    created_at: new Date().toISOString(),
                    updated_at: null,
                    items: newInvoice.items.map((item, i) => ({
                        id: -(Date.now() + i),
                        invoice_id: -Date.now(),
                        description: item.description,
                        quantity: item.quantity,
                        unit_price: item.unit_price
                    })),
                    payments: []
                };
                queryClient.setQueryData<InvoiceResponse[]>(
                    ['invoices', 0, 100],
                    [optimistic, ...previousInvoices]
                );
            }

            return { previousInvoices };
        },

        onError: (error, _variables, context) => {
            if (context?.previousInvoices) {
                queryClient.setQueryData(['invoices', 0, 100], context.previousInvoices);
            }
            toast.error(extractErrorMessage(error));
        },

        onSuccess: () => {
            toast.success('Invoice created');
        },

        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['invoices'] });
        },
    });
}
