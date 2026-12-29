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
    /** A decimal on the server: a line can be 2.5 hours. */
    quantity: number | string;
    unit_price: number;
    /** What a printed GST invoice needs, per line. */
    hsn_sac?: string | null;
    unit?: string | null;
    taxable_value?: number | string | null;
    tax_rate_bp?: number | null;
    cgst_amount?: number | string | null;
    sgst_amount?: number | string | null;
    igst_amount?: number | string | null;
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

export interface CreditNoteResponse {
    id: number;
    invoice_id: number;
    number: string;
    amount: number;
    /** The invoice's currency, not the workspace's: a note belongs to the document. */
    currency: string;
    reason: string;
    created_at: string | null;
}

export interface InvoiceResponse {
    id: number;
    tenant_id: number;
    contact_id: number;
    // Who the invoice is for, from the server. Null when the contact is gone.
    contact_name?: string | null;
    // The number a send would use and what WhatsApp last said about it, so the
    // send dialog can warn before the button instead of after the failure.
    contact_phone?: string | null;
    contact_whatsapp_state?: string | null;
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
    /** What credit notes have taken off this invoice. */
    amount_credited: number;
    /** The notes themselves, each in the invoice's own currency. */
    credit_notes: CreditNoteResponse[];
    /** What is still owed: the total, less paid, less credited. Server-computed. */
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
    /** The invoice as Lyxa issued it. Null on an imported one. */
    invoice_number?: string | null;
    financial_year?: string | null;
    issued_at?: string | null;
    place_of_supply_state_code?: string | null;
    place_of_supply_state_name?: string | null;
    tax_treatment?: string | null;
    reverse_charge?: boolean;
    subtotal?: number | string | null;
    tax_total?: number | string | null;
    recipient_name?: string | null;
    recipient_gstin?: string | null;
    recipient_state_code?: string | null;
    recipient_address?: string | null;
    // The supplier as the document was issued under, copied onto the invoice at
    // issue time. A printed tax invoice keeps saying what it said when it was
    // issued, so these win over the live workspace identity.
    issuer_name?: string | null;
    issuer_gstin?: string | null;
    issuer_state_code?: string | null;
    issuer_address?: string | null;
    delivery_state_code?: string | null;
    delivery_address?: string | null;
    cancelled_at?: string | null;
    void_reason?: string | null;
}
