# app/services/company_backfill.py
"""
The one-time turn from typed text to records.

It lives here, as SQL text, so the migration and the test that proves it ran are
the same statements. A backfill that exists only inside a migration is a backfill
nobody can test without building a database from scratch, and one that exists in
two places drifts.

Safe to run twice: both inserts are `ON CONFLICT DO NOTHING`, so a workspace that
already has the records keeps them.
"""

BACKFILL_SQL = """
-- No unique index on the name: two firms in different towns can share one, and a
-- constraint that refuses the second is a constraint somebody works around by
-- typing "Acme (Salem)". So the statement guards itself instead, which is also
-- what makes running it twice safe.
INSERT INTO companies (tenant_id, name)
SELECT DISTINCT c.tenant_id, initcap(trim(c.custom_fields->>'company'))
FROM contacts c
WHERE c.custom_fields->>'company' IS NOT NULL
  AND trim(c.custom_fields->>'company') <> ''
  AND NOT EXISTS (
      SELECT 1 FROM companies existing
      WHERE existing.tenant_id = c.tenant_id
        AND lower(existing.name) = lower(initcap(trim(c.custom_fields->>'company')))
  );

INSERT INTO contact_companies (tenant_id, contact_id, company_id, is_primary)
SELECT c.tenant_id, c.id, co.id, true
FROM contacts c
JOIN companies co
  ON co.tenant_id = c.tenant_id
 AND co.name = initcap(trim(c.custom_fields->>'company'))
WHERE c.custom_fields->>'company' IS NOT NULL
  AND trim(c.custom_fields->>'company') <> ''
ON CONFLICT DO NOTHING;
"""
