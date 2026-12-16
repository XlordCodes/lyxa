# app/core/invoice_status.py
"""
The statuses an invoice can be in, and which of them mean money.

They were written as string literals in six places, and the literals disagreed:
the payment path started writing "partial" while every query that asks "what is
owed" still looked for ("issued", "sent", "overdue"). The result was a part-paid
invoice that existed, showed on no receivables board, was never chased by
dunning, never reached the follow-up queue, and was missing from both report
figures - while the customer still owed the balance.

One definition, imported by everything that asks the question:

- ``DRAFT`` has not been issued: no number, no tax document, no money.
- ``ISSUED`` has been issued and nothing has been paid.
- ``PARTIAL`` has been issued and some money has been received.
- ``PAID`` has been issued and settled.
- ``CANCELLED`` was withdrawn. It is never money.

``ISSUED_STATUSES`` is "an invoice exists in the register" - what a month's
invoiced total counts. ``OWED_STATUSES`` is "somebody still owes something" -
what the receivables board, dunning, the follow-up queue and the assistant read.
A caller that needs the amount still owed subtracts the payments; these constants
only answer which rows to look at.
"""

DRAFT = "draft"
ISSUED = "issued"
PARTIAL = "partial"
PAID = "paid"
CANCELLED = "cancelled"

#: Statuses written by this product. Kept as a tuple so a query can filter on it.
ALL_STATUSES = (DRAFT, ISSUED, PARTIAL, PAID, CANCELLED)

#: An invoice that exists in the register: issued, part-paid or paid.
ISSUED_STATUSES = (ISSUED, PARTIAL, PAID)

#: An invoice somebody still owes money on.
OWED_STATUSES = (ISSUED, PARTIAL)
