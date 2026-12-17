# Who commits, and why it matters

One sentence, because three separate features were silently lossy without it:

**`get_db()` closes the request session without committing, so anything written
after the last commit in a request is rolled back.**

The rule that follows:

- **The service owns the transaction.** It writes the change, writes the audit
  row beside it, and commits once at the end. Both land or neither does.
- **Repos flush, they do not commit.** A repo that commits inside itself ends the
  transaction, so an audit row written after it is flushed into a transaction
  nothing will ever commit. Five deal writes once left zero rows in the trail
  while the changes themselves persisted.
- **A writer with no service above it commits itself.** `export_guard.record` is
  called straight from the route, so it commits its own row; the audit log held
  no export at all until it did.
- **A worker or a script commits its own session.** Nothing else will.

Two tests hold the line: `tests/unit/test_an_audit_write_is_committed.py` walks
the services and fails when a function logs an audit event and never commits,
and `tests/integration/test_an_audit_row_survives_its_request.py` performs the
write and reads the audit table back rather than trusting the response code.
