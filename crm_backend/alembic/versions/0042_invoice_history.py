"""every money change on an invoice, written by the database

Revision ID: 0042_invoice_history
Revises: 0041_message_search_index
Create Date: 2026-12-14

The audit log records what a caller chooses to pass it, which means the record
depends on every code path remembering. This table does not: the rows are
written by triggers on the tables themselves, so an update that skips the
service still leaves a row, and a change made by hand in psql leaves one too.

Money is stored as text in the snapshot, not as a JSON number: 1180.00 read back
through JSON becomes 1180.0, and a trail that rounds the amount it is keeping is
not a trail of the amount.

What is captured, as before and after: the invoice's money and tax fields, the
money fields of each line item, and the money fields of each payment. Who comes
from app.current_user_id, which the session sets on every transaction, and when
from the database clock rather than the caller's.

The table only ever appends. A trigger refuses UPDATE and DELETE on it, so the
trail cannot be edited by the application or by a person with the application's
credentials; only a database superuser can rewrite history, and that is a
property of Postgres rather than of this design.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0042_invoice_history"
down_revision: Union[str, Sequence[str], None] = "0041_message_search_index"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INVOICE_FIELDS = """
    'total_amount', NEW.total_amount::text,
    'currency', NEW.currency,
    'status', NEW.status,
    'subtotal', NEW.subtotal::text,
    'tax_total', NEW.tax_total::text,
    'tax_treatment', NEW.tax_treatment,
    'place_of_supply_state_code', NEW.place_of_supply_state_code,
    'invoice_number', NEW.invoice_number,
    'recipient_gstin', NEW.recipient_gstin,
    'due_date', NEW.due_date,
    'cancelled_at', NEW.cancelled_at,
    'void_reason', NEW.void_reason
"""


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE invoice_history (
            id BIGSERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            invoice_id INTEGER NOT NULL,
            entity VARCHAR(16) NOT NULL,
            entity_id INTEGER,
            action VARCHAR(16) NOT NULL,
            changed_by INTEGER,
            changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            before JSONB,
            after JSONB
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_invoice_history_invoice ON invoice_history "
        "(tenant_id, invoice_id, changed_at DESC)"
    )
    # The same policy every other tenant table carries, from the same helper.
    # Written by hand it was missing the cross-tenant bypass branch, and the
    # schema guard caught it: a table with its own version of the policy is a
    # table that behaves differently from the rest of the product.
    for statement in policy_statements("invoice_history", "tenant_id"):
        op.execute(statement)

    # Append only: the trail is not a table the application may edit.
    op.execute(
        """
        CREATE FUNCTION invoice_history_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'invoice_history is append only: % refused', TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_invoice_history_append_only "
        "BEFORE UPDATE OR DELETE ON invoice_history "
        "FOR EACH ROW EXECUTE FUNCTION invoice_history_is_append_only()"
    )

    # One writer for every money table, called by a trigger rather than a caller.
    op.execute(
        f"""
        CREATE FUNCTION invoice_history_capture() RETURNS trigger AS $$
        DECLARE
            v_tenant INTEGER;
            v_invoice INTEGER;
            v_entity VARCHAR(16);
            v_entity_id INTEGER;
            v_action VARCHAR(16);
            v_before JSONB;
            v_after JSONB;
            v_actor INTEGER;
        BEGIN
            v_actor := NULLIF(current_setting('app.current_user_id', true), '')::int;

            IF TG_TABLE_NAME = 'invoices' THEN
                v_entity := 'invoice';
                v_invoice := COALESCE(NEW.id, OLD.id);
                v_entity_id := v_invoice;
                v_tenant := COALESCE(NEW.tenant_id, OLD.tenant_id);
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE jsonb_build_object(
                    'total_amount', OLD.total_amount::text, 'currency', OLD.currency, 'status', OLD.status,
                    'subtotal', OLD.subtotal::text, 'tax_total', OLD.tax_total::text, 'tax_treatment', OLD.tax_treatment,
                    'place_of_supply_state_code', OLD.place_of_supply_state_code,
                    'invoice_number', OLD.invoice_number, 'recipient_gstin', OLD.recipient_gstin,
                    'due_date', OLD.due_date, 'cancelled_at', OLD.cancelled_at, 'void_reason', OLD.void_reason
                ) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE jsonb_build_object(
                    'total_amount', NEW.total_amount::text, 'currency', NEW.currency, 'status', NEW.status,
                    'subtotal', NEW.subtotal::text, 'tax_total', NEW.tax_total::text, 'tax_treatment', NEW.tax_treatment,
                    'place_of_supply_state_code', NEW.place_of_supply_state_code,
                    'invoice_number', NEW.invoice_number, 'recipient_gstin', NEW.recipient_gstin,
                    'due_date', NEW.due_date, 'cancelled_at', NEW.cancelled_at, 'void_reason', NEW.void_reason
                ) END;
                -- An update that changed none of the money fields is not a money change.
                IF TG_OP = 'UPDATE' AND v_before = v_after THEN
                    RETURN NULL;
                END IF;

            ELSIF TG_TABLE_NAME = 'invoice_items' THEN
                v_entity := 'invoice_item';
                v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
                v_entity_id := COALESCE(NEW.id, OLD.id);
                -- A line item has no tenant of its own: its policy asks the invoice.
                SELECT tenant_id INTO v_tenant FROM invoices WHERE id = v_invoice;
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE jsonb_build_object(
                    'description', OLD.description, 'quantity', OLD.quantity::text, 'unit_price', OLD.unit_price::text,
                    'taxable_value', OLD.taxable_value::text, 'tax_rate_bp', OLD.tax_rate_bp,
                    'cgst_amount', OLD.cgst_amount::text, 'sgst_amount', OLD.sgst_amount::text, 'igst_amount', OLD.igst_amount::text
                ) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE jsonb_build_object(
                    'description', NEW.description, 'quantity', NEW.quantity::text, 'unit_price', NEW.unit_price::text,
                    'taxable_value', NEW.taxable_value::text, 'tax_rate_bp', NEW.tax_rate_bp,
                    'cgst_amount', NEW.cgst_amount::text, 'sgst_amount', NEW.sgst_amount::text, 'igst_amount', NEW.igst_amount::text
                ) END;

            ELSE  -- payments
                v_entity := 'payment';
                v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
                v_entity_id := COALESCE(NEW.id, OLD.id);
                v_tenant := COALESCE(NEW.tenant_id, OLD.tenant_id);
                IF v_tenant IS NULL THEN
                    SELECT tenant_id INTO v_tenant FROM invoices WHERE id = v_invoice;
                END IF;
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE (to_jsonb(OLD) - 'created_at') || jsonb_build_object('amount', OLD.amount::text) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE (to_jsonb(NEW) - 'created_at') || jsonb_build_object('amount', NEW.amount::text) END;
            END IF;

            INSERT INTO invoice_history
                (tenant_id, invoice_id, entity, entity_id, action, changed_by, before, after)
            VALUES (v_tenant, v_invoice, v_entity, v_entity_id, v_action, v_actor, v_before, v_after);
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_invoice_history_invoices AFTER INSERT OR UPDATE ON invoices "
        "FOR EACH ROW EXECUTE FUNCTION invoice_history_capture()"
    )
    op.execute(
        "CREATE TRIGGER trg_invoice_history_items AFTER INSERT OR UPDATE OR DELETE ON invoice_items "
        "FOR EACH ROW EXECUTE FUNCTION invoice_history_capture()"
    )
    op.execute(
        "CREATE TRIGGER trg_invoice_history_payments AFTER INSERT OR UPDATE OR DELETE ON payments "
        "FOR EACH ROW EXECUTE FUNCTION invoice_history_capture()"
    )


def downgrade() -> None:
    for trigger, table in (
        ("trg_invoice_history_payments", "payments"),
        ("trg_invoice_history_items", "invoice_items"),
        ("trg_invoice_history_invoices", "invoices"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS invoice_history_capture()")
    op.execute("DROP TRIGGER IF EXISTS trg_invoice_history_append_only ON invoice_history")
    op.execute("DROP FUNCTION IF EXISTS invoice_history_is_append_only()")
    op.execute("DROP TABLE IF EXISTS invoice_history")
