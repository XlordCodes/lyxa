# Invoice numbering

How Northstar numbers an invoice it issues, what happens to a number when an
issue fails, and what an accountant should expect to see in the series.

## The shape of a number

`<prefix>/<financial year>/<serial>` — for example `INV/2026-27/0007`.

- **Prefix** is the workspace's own, set in Settings (`invoice_series_prefix`,
  four characters by default `INV`). The whole number must fit Rule 46's 16
  characters, and an issue is refused rather than truncated if the prefix makes
  it longer.
- **Financial year** is the Indian year the invoice is dated in, read in IST:
  `2026-27` runs from 1 April 2026 to 31 March 2027. A document dated 31 March
  belongs to the year that is ending.
- **Serial** is a whole number with no padding rules of its own; it is printed
  as at least four digits and grows past four when the workspace issues more
  than 9,999 invoices in a year.

The series is **per workspace**. Two workspaces both start at `0001`, and that
is correct: they are different suppliers with different GSTINs.

## How a serial is allocated

One statement, inside the transaction that writes the invoice:

```sql
UPDATE tenants SET next_invoice_serial = next_invoice_serial + 1
 WHERE id = :tenant_id
RETURNING next_invoice_serial - 1 AS serial
```

Postgres takes a row lock on the workspace row and holds it until the
transaction ends, so two issues racing in the same workspace are serialised by
the database rather than by application code: the second waits, then reads the
counter the first left behind. Nothing in the application takes a lock of its
own, and there is no read-then-write anywhere in the path.

The backstop is a unique index, `uq_invoice_tenant_fy_number` on
`(tenant_id, financial_year, invoice_number)` where the number is not null. If
anything ever allocated a number outside this statement, the database refuses
the duplicate instead of writing a second document with the same number. That
index is not the mechanism; it is the thing that turns a bug into an error
rather than into a customer's problem.

The counter lives on the workspace row rather than in a separate counter table
because there is exactly one series per workspace today. If a workspace ever
needs two concurrent series (say a separate one per branch), the counter moves
to a `(tenant_id, series)` row and the same `UPDATE ... RETURNING` applies to it.

## What a failed issue does to the series

**A rolled-back issue consumes no number.** The counter update is part of the
same transaction as the invoice row, the line items and the ledger entries, so a
failure anywhere — a refused validation, a ledger write that throws, a dropped
connection — rolls the counter back with everything else. The next successful
issue takes that number.

That gives a series with **no gaps and no reuse of a number a buyer has seen**.
The two are the same property seen from two sides: a number is only ever
consumed by a transaction that commits, and a committed invoice keeps its number
forever, including when it is later cancelled or voided. A cancelled invoice
keeps its serial and gains a cancellation date; it is never renumbered and its
number is never reissued.

This is worth stating plainly because the opposite choice is also defensible.
Many systems take the number from a sequence before the work, which leaves a gap
whenever a transaction fails, and accountants are used to explaining gaps as
"numbers were spoiled". Here there are no spoiled numbers to explain, and a
series that runs 1, 2, 3 with no jumps is easier to reconcile against a
register. What a series here cannot tell you is that an issue was attempted and
failed — that is in the logs, not in the numbering.

## The year does not reset the serial

The counter runs across financial years: if the last invoice of 2025-26 was
`INV/2025-26/0142`, the first of 2026-27 is `INV/2026-27/0143`. The number stays
unique because the year is part of it, and the series stays monotonic per
workspace.

Two reasons for that choice over a per-year reset:

- A reset needs a second thing to go wrong. A per-year counter has to notice the
  year changed, and an invoice issued on 2 April for a March sale has to find the
  counter for the year the document belongs to, not the year it is being typed
  in. With one counter, a back-dated issue just takes the next number.
- The serial is not the compliance artefact on its own; the full number is. GST
  asks for a consecutive serial per series, and this is consecutive — the year
  in the middle of the number is what makes the roll-over unambiguous.

If an accountant wants the serial to restart each April, that is a change of
series definition rather than a bug fix, and it needs the per-year counter
described above plus a decision about invoices issued for a prior year.

## What proves it

`crm_backend/tests/integration/test_invoice_serial_concurrency.py`:

- eight issues fired at the same instant, each on its own connection, must
  produce exactly `0001` to `0008`, all distinct;
- the same harness run against a max-plus-one allocator must collide, which is
  what stops the first test from being a test that cannot fail;
- the unique index refuses a duplicate number inserted directly;
- a ledger failure after the serial is taken leaves no invoice and the next
  issue takes the number that was rolled back.
