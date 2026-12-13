"""tax identity on the workspace, the customer and the invoice line

Revision ID: 0034_gst_tax_identity
Revises: 0033_contact_search_indexes
Create Date: 2026-12-13

GST is in scope by the user's decision, so an invoice stops being only a
document somebody else issued. This revision adds the columns; nothing issues an
invoice yet and no route reads them.

The shape follows Rule 46 of the CGST Rules, which fixes the field list: the
supplier's name, address and GSTIN; a serial of at most 16 characters, unique
within the financial year; the date; the recipient's name, address and GSTIN
when registered; HSN or SAC; description; quantity and unit; total value;
taxable value; rate; tax amount; place of supply with the state name when
inter-state; the delivery address when it differs; the reverse-charge flag; and
CGST, SGST and IGST in separate columns.

Three choices worth knowing about:

- **Rates are basis points, integers.** 18% is 1800. A rate stored as 0.18 is a
  rate that rounds, and the schema test that walks every money column for a
  float would have nothing to say about a rate it never sees.
- **Quantity becomes numeric(12,3).** Two and a half hours is a real line, and
  an integer column cannot say it.
- **The recipient's details are copied onto the invoice.** A document already
  in a buyer's hands must not change because somebody edited the contact.

Money columns are numeric(12,2) rather than the numeric(10,2) used elsewhere:
a rupee amount over ten crore is not exotic for a GST invoice, and widening a
column later means rewriting the table.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0034_gst_tax_identity"
down_revision: Union[str, Sequence[str], None] = "0033_contact_search_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- the supplier -------------------------------------------------------
    op.add_column("tenants", sa.Column("legal_name", sa.String(160), nullable=True))
    op.add_column("tenants", sa.Column("gstin", sa.String(15), nullable=True))
    op.add_column("tenants", sa.Column("state_code", sa.String(2), nullable=True))
    op.add_column("tenants", sa.Column("address_line1", sa.String(160), nullable=True))
    op.add_column("tenants", sa.Column("address_line2", sa.String(160), nullable=True))
    op.add_column("tenants", sa.Column("city", sa.String(80), nullable=True))
    op.add_column("tenants", sa.Column("postal_code", sa.String(10), nullable=True))
    op.add_column("tenants", sa.Column("invoice_series_prefix", sa.String(8), nullable=True))
    op.add_column(
        "tenants",
        sa.Column("next_invoice_serial", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "tenants", sa.Column("first_invoice_issued_at", sa.DateTime(timezone=True), nullable=True)
    )

    # --- the customer -------------------------------------------------------
    op.add_column("contacts", sa.Column("gstin", sa.String(15), nullable=True))
    op.add_column("contacts", sa.Column("billing_state_code", sa.String(2), nullable=True))
    op.add_column("contacts", sa.Column("billing_address", sa.Text(), nullable=True))
    op.add_column("contacts", sa.Column("shipping_state_code", sa.String(2), nullable=True))
    op.add_column("contacts", sa.Column("shipping_address", sa.Text(), nullable=True))

    # --- the invoice --------------------------------------------------------
    op.add_column("invoices", sa.Column("invoice_number", sa.String(16), nullable=True))
    op.add_column("invoices", sa.Column("financial_year", sa.String(7), nullable=True))
    op.add_column("invoices", sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("invoices", sa.Column("place_of_supply_state_code", sa.String(2), nullable=True))
    op.add_column("invoices", sa.Column("place_of_supply_state_name", sa.String(80), nullable=True))
    op.add_column("invoices", sa.Column("tax_treatment", sa.String(16), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("reverse_charge", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("invoices", sa.Column("subtotal", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoices", sa.Column("tax_total", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoices", sa.Column("recipient_name", sa.String(160), nullable=True))
    op.add_column("invoices", sa.Column("recipient_gstin", sa.String(15), nullable=True))
    op.add_column("invoices", sa.Column("recipient_state_code", sa.String(2), nullable=True))
    op.add_column("invoices", sa.Column("recipient_address", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("delivery_state_code", sa.String(2), nullable=True))
    op.add_column("invoices", sa.Column("delivery_address", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("invoices", sa.Column("void_reason", sa.String(200), nullable=True))

    # A serial is unique per workspace per financial year. Partial, because an
    # imported invoice has no number of ours and must not collide with another.
    op.create_index(
        "uq_invoice_tenant_fy_number",
        "invoices",
        ["tenant_id", "financial_year", "invoice_number"],
        unique=True,
        postgresql_where=sa.text("invoice_number IS NOT NULL"),
    )
    # Rule 46 caps the serial at 16 characters. The column width is what
    # enforces it: a check constraint on the same column could never fire,
    # because varchar(16) refuses the value first.

    # --- the line -----------------------------------------------------------
    op.alter_column(
        "invoice_items",
        "quantity",
        existing_type=sa.Integer(),
        type_=sa.Numeric(12, 3),
        existing_nullable=True,
        postgresql_using="quantity::numeric(12,3)",
    )
    op.add_column("invoice_items", sa.Column("hsn_sac", sa.String(8), nullable=True))
    op.add_column("invoice_items", sa.Column("unit", sa.String(16), nullable=True))
    op.add_column("invoice_items", sa.Column("taxable_value", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoice_items", sa.Column("tax_rate_bp", sa.Integer(), nullable=True))
    op.add_column("invoice_items", sa.Column("cgst_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoice_items", sa.Column("sgst_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoice_items", sa.Column("igst_amount", sa.Numeric(12, 2), nullable=True))


def downgrade() -> None:
    for column in (
        "igst_amount",
        "sgst_amount",
        "cgst_amount",
        "tax_rate_bp",
        "taxable_value",
        "unit",
        "hsn_sac",
    ):
        op.drop_column("invoice_items", column)
    op.alter_column(
        "invoice_items",
        "quantity",
        existing_type=sa.Numeric(12, 3),
        type_=sa.Integer(),
        existing_nullable=True,
        postgresql_using="quantity::integer",
    )

    op.drop_index("uq_invoice_tenant_fy_number", table_name="invoices")
    for column in (
        "void_reason",
        "cancelled_at",
        "delivery_address",
        "delivery_state_code",
        "recipient_address",
        "recipient_state_code",
        "recipient_gstin",
        "recipient_name",
        "tax_total",
        "subtotal",
        "reverse_charge",
        "tax_treatment",
        "place_of_supply_state_name",
        "place_of_supply_state_code",
        "issued_at",
        "financial_year",
        "invoice_number",
    ):
        op.drop_column("invoices", column)

    for column in (
        "shipping_address",
        "shipping_state_code",
        "billing_address",
        "billing_state_code",
        "gstin",
    ):
        op.drop_column("contacts", column)

    for column in (
        "first_invoice_issued_at",
        "next_invoice_serial",
        "invoice_series_prefix",
        "postal_code",
        "city",
        "address_line2",
        "address_line1",
        "state_code",
        "gstin",
        "legal_name",
    ):
        op.drop_column("tenants", column)
