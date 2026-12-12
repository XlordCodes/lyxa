export interface InvoiceItemCreate {
    description: string;
    quantity: number;
    unit_price: number;
}

export interface InvoiceCreate {
    contact_id: number;
    currency?: string;
    due_date?: string;
    items: InvoiceItemCreate[];
}

export interface InvoiceItemResponse {
    id: number;
    invoice_id: number;
    description: string;
    quantity: number;
    unit_price: number;
}

export interface PaymentResponse {
    id: number;
    invoice_id: number;
    amount: number;
    method: string;
    reference_id: string | null;
    payment_date: string;
    tenant_id: number;
}

export interface InvoiceResponse {
    id: number;
    tenant_id: number;
    contact_id: number;
    // Who the invoice is for, from the server. Null when the contact is gone.
    contact_name?: string | null;
    total_amount: number;
    currency: string;
    status: string;
    due_date: string | null;
    created_at: string;
    updated_at: string | null;
    items: InvoiceItemResponse[];
    payments: PaymentResponse[];
    /** Server-computed, so the client never does money arithmetic of its own. */
    amount_paid: number;
    balance: number;
    // The invoice as the workspace's accounting tool issued it. This product
    // carries the document and never issues one, so these are what the document
    // says, and there is no number of our own beside them.
    document_file_id?: number | null;
    document_issuer?: string | null;
    document_number?: string | null;
    document_date?: string | null;
    /** Outcome of the last invoice email, once the worker has run. */
    last_email_status?: string | null;
    last_email_error?: string | null;
    last_emailed_at?: string | null;
}
