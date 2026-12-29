export type LeadStatus = "new" | "contacted" | "qualified" | "converted";

export interface LeadOut {
    id: number;
    name: string;
    email: string | null;
    phone: string | null;
    status: LeadStatus;
    created_at: string;
    tenant_id: number;
    // Null when the owner has left the workspace: the lead stays, unowned.
    owner_id: number | null;
    /** The contact this lead is, when someone linked one. Null means nobody did. */
    contact_id?: number | null;
    contact_name?: string | null;
    /**
     * Whether WhatsApp can reach this lead's number. False for a landline: the
     * record keeps the number the customer gave, but nothing can be sent to it.
     */
    whatsapp_reachable?: boolean;
}

export interface LeadUpdate {
    name?: string;
    email?: string;
    status?: LeadStatus;
    phone?: string;
    contact_id?: number | null;
}

export interface ContactOut {
    id: number;
    name: string;
    email: string | null;
    phone: string | null;
    custom_fields: Record<string, unknown> | null;
    tenant_id: number | null;
    // Null when the person who entered it has left: the contact stays, unowned.
    owner_id: number | null;
    created_at: string;
}

/**
 * What this workspace calls a stage.
 *
 * It was six fixed words. The stages are rows the business names and orders, so
 * this is a string and the board reads the rows: `DealStageRow` below.
 */
export type DealStage = string;

/** One column on this workspace's board, as the API returns it. */
export interface DealStageRow {
    id: number;
    name: string;
    position: number;
    probability: number | null;
    is_won: boolean;
    is_closed: boolean;
}

export interface DealOut {
    id: number;
    /** Null when the deal belongs to a customer directly: a repeat order with no lead. */
    lead_id: number | null;
    value_cents: number;
    /** The deal's own three-letter code. A deal is priced when it is written, so
     *  a later change to the workspace's currency does not restate it. */
    currency: string;
    seller_id: number | null;
    tenant_id: number;
    created_at: string;
    /** The row the deal stands in. Every write names this, never the word. */
    stage_id?: number | null;
    /** What the workspace calls that stage, read back for display. */
    stage?: DealStage;
    lead_name?: string | null;
    /** Whichever way it is attached: resolved on the server by deal_identity. */
    contact_id?: number | null;
    contact_name?: string | null;
    /** When it is expected to close, and how likely it is. The stored figures: */
    /** a forecast reads these, never a guess from the stage. */
    expected_close_date?: string | null;
    probability?: number | null;
    lost_reason?: string | null;
}

// --- Create DTOs (mirrors backend Pydantic schemas) ---

export interface ContactCreate {
    name: string;
    email?: string;
    phone?: string;
}

export interface LeadCreate {
    name: string;
    email?: string;
    phone?: string;
    contact_id?: number;
}
