import { errorMessage } from '@/lib/pagination'
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';
import { InvoiceResponse } from '@/types/finance';
import { refreshAfterSend } from '@/lib/afterSend';

function extractErrorMessage(error: unknown): string {
    // The shared reader: it knows the app's error envelope, the field list a 422
    // carries, and the difference between a timeout and a refusal.
    return errorMessage(error) || 'Unexpected error';
}

export interface UploadedFile {
    id: number;
    filename: string;
    mime_type: string;
    byte_size: number;
}

export interface AttachDocumentInput {
    invoiceId: number;
    file: File;
    issuer: string;
    number: string;
    documentDate: string;
}

/**
 * Store the document and record what it says on the invoice.
 *
 * Two calls, in this order, because the invoice points at a stored file: an
 * upload that fails leaves the record untouched rather than pointing at a file
 * that is not there.
 */
export function useAttachInvoiceDocument() {
    const queryClient = useQueryClient();
    return useMutation<InvoiceResponse, Error, AttachDocumentInput>({
        mutationFn: async (input: AttachDocumentInput): Promise<InvoiceResponse> => {
            const form = new FormData();
            form.append('file', input.file);
            const upload = await api.post<UploadedFile>('/files', form, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
            const response = await api.put<InvoiceResponse>(
                `/finance/invoices/${input.invoiceId}/document`,
                {
                    file_id: upload.data.id,
                    issuer: input.issuer,
                    number: input.number,
                    document_date: input.documentDate,
                },
            );
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['invoices'] });
            toast.success('Document attached');
        },
        onError: (error) => {
            toast.error(extractErrorMessage(error));
        },
    });
}

export interface SendDocumentInput {
    invoiceId: number;
    toNumber?: string;
    caption?: string;
}

export interface SentDocument {
    status: string;
    message_id: number;
    provider_message_id: string | null;
    to_number: string;
    file_id: number;
    filename: string;
}

/**
 * Send the attached document to the customer on WhatsApp.
 *
 * The server refuses when there is no document, no number, no consent, or the
 * 24-hour window is closed, and says which in its own words. Those refusals are
 * the answer, so the screen shows them rather than a generic failure.
 */
export function useSendInvoiceDocument() {
    const queryClient = useQueryClient();
    return useMutation<SentDocument, Error, SendDocumentInput>({
        mutationFn: async (input: SendDocumentInput): Promise<SentDocument> => {
            const response = await api.post<SentDocument>(
                `/finance/invoices/${input.invoiceId}/send-document`,
                {
                    to_number: input.toNumber?.trim() || null,
                    caption: input.caption?.trim() || null,
                },
            );
            return response.data;
        },
        onSuccess: (sent) => {
            // The document landed in a thread as well as on the invoice, so the
            // thread it landed in is stale too.
            refreshAfterSend(queryClient, { toNumber: sent?.to_number ?? null });
        },
    });
}
