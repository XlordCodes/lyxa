export interface Conversation {
    id: number;
    tenant_id: number | null;
    customer_number: string;
    created_at: string;
    last_message_at: string;
    /** The contact this number belongs to here, when one does. */
    contact_id?: number | null;
    contact_name?: string | null;
}

export interface MessageMedia {
    id: number;
    kind: 'image' | 'audio' | 'video' | 'document';
    mime_type: string | null;
    byte_size: number | null;
    filename: string | null;
    /** stored | pending | too_large | failed */
    state: string;
    /** Why it is not stored, in a sentence the API wrote. */
    detail: string | null;
}

export interface ChatMessage {
    id: number;
    conversation_id: number;
    message_id: string | null;
    from_number: string;
    text: string;
    message_type: string;
    language: string;
    intent: string;
    sentiment: string;
    created_at: string;
    media?: MessageMedia | null;
}

export interface AISuggestion {
    id: number;
    suggestion: string;
    rank: number;
}
