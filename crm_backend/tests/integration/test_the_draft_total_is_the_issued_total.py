# The draft total is the issued total
#
# The class: **the same number computed twice.** A draft invoice's total was added
# up unrounded, and the issuer rounded every line before adding it. On a
# fractional quantity the two disagree by a paisa, so the figure a person reads on
# the draft is not the figure the invoice carries once it is issued - and neither
# number is wrong by its own rule.
#
# This is the user-visible half of that: the draft that is created and the invoice
# that comes out of it agree, for lines where the old arithmetic did not.

from decimal import Decimal

from app.schemas.finance import InvoiceCreate, InvoiceItemCreate
from app.services.finance_service import FinanceService


def _draft(db_session, tenant_id: int, contact_id: int):
    schema = InvoiceCreate(
        contact_id=contact_id,
        currency="INR",
        items=[
            InvoiceItemCreate(description="Half an hour", quantity=Decimal("0.5"), unit_price=Decimal("10.01")),
            InvoiceItemCreate(description="Another half", quantity=Decimal("0.5"), unit_price=Decimal("10.01")),
        ],
    )
    return FinanceService(db_session).create_invoice(tenant_id, schema)


def test_the_draft_total_rounds_each_line_before_adding(
    db_session, test_workspace, test_user
):
    from app.models.crm import Contact

    tenant, _roles = test_workspace
    contact = Contact(tenant_id=tenant.id, name="Asha", owner_id=test_user.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    invoice = _draft(db_session, tenant.id, contact.id)

    # 5.01 + 5.01. Adding first and rounding once would give 10.01, which is what
    # this draft used to say.
    assert Decimal(str(invoice.total_amount)) == Decimal("10.02")
