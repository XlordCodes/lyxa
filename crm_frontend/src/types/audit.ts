export interface ActivityFeedItem {
    id: number;
    message: string;
    category: string;
    created_at: string;
    user_id?: number | null;
    user?: AuditActor | null;
}

// Phase 11: Matches the backend AuditLogOut Pydantic schema
export interface AuditActor {
    id: number;
    email: string;
}

/** One value in a change: a column's value, or the before/after pair. */
export type AuditValue = string | number | boolean | null;
export type AuditChange = AuditValue | { old?: AuditValue; new?: AuditValue };

export interface AuditLogOut {

    id: number;
    action: string;
    entity: string;
    entity_id: number | null;
    // A field's old and new value, or a whole column's. The values are the JSON
    // scalars a row holds, so a reader cannot treat one as an error object.
    changes: Record<string, AuditChange> | null;
    meta: Record<string, unknown> | null;
    actor_id: number | null;
    actor: AuditActor | null;
    created_at: string;
}
