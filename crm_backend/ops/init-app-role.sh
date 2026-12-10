#!/bin/bash
#
# Creates the role the application connects as.
#
# Postgres lets superusers and table owners past row level security, and the
# postgres image creates POSTGRES_USER as a superuser. The API must therefore
# connect as this role instead, or the tenant policies in
# alembic/versions/9f2c1a7b4e10_add_tenant_rls_policies.py do nothing.
#
# Runs automatically on a fresh volume via docker-entrypoint-initdb.d. It is
# safe to re-run by hand on an existing database:
#
#   docker compose exec -e APP_DB_PASSWORD=... db /docker-entrypoint-initdb.d/10-app-role.sh
#
set -euo pipefail

APP_ROLE="${APP_DB_USER:-crm_app}"
APP_PASSWORD="${APP_DB_PASSWORD:-}"

if [ -z "$APP_PASSWORD" ]; then
  echo "APP_DB_PASSWORD is required: refusing to create a role with no password." >&2
  exit 1
fi

psql -v ON_ERROR_STOP=1 \
     -v app_role="$APP_ROLE" \
     -v app_password="$APP_PASSWORD" \
     -v db_name="$POSTGRES_DB" \
     --username "$POSTGRES_USER" \
     --dbname "$POSTGRES_DB" <<'SQL'
-- 1. The role itself.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role') THEN
        EXECUTE format('CREATE ROLE %I LOGIN PASSWORD %L', :'app_role', :'app_password');
    ELSE
        EXECUTE format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'app_role', :'app_password');
    END IF;
END
$$;

-- 2. It must not be a superuser, and it does not need to create databases or
--    other roles. FORCE ROW LEVEL SECURITY keeps the policies applying to it
--    even where it owns the table.
ALTER ROLE :"app_role" NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

GRANT CONNECT ON DATABASE :"db_name" TO :"app_role";
GRANT USAGE, CREATE ON SCHEMA public TO :"app_role";

-- 3. Existing objects. On a fresh volume this is a no-op; on an existing
--    database it is what lets the app keep working after the switch.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_role";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"app_role";

-- 4. Ownership, so alembic can run as the app role (the API container runs
--    "alembic upgrade head" at startup) and so FORCE policies are the only
--    thing standing between tenants.
DO $$
DECLARE obj record;
BEGIN
    FOR obj IN
        SELECT tablename AS name, 'TABLE' AS kind FROM pg_tables WHERE schemaname = 'public'
        UNION ALL
        SELECT viewname, 'VIEW' FROM pg_views WHERE schemaname = 'public'
        UNION ALL
        SELECT sequencename, 'SEQUENCE' FROM pg_sequences WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER %s public.%I OWNER TO %I', obj.kind, obj.name, :'app_role');
    END LOOP;
END
$$;

-- 5. Anything created later by migrations.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_role";
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_role";

SELECT :'app_role' AS role_ready,
       (SELECT rolsuper FROM pg_roles WHERE rolname = :'app_role') AS is_superuser;
SQL
