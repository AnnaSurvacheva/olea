\set ON_ERROR_STOP on
\getenv app_password POSTGRES_APP_PASSWORD
\getenv migration_password POSTGRES_MIGRATION_PASSWORD

SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET pg_stat_statements.track = 'none';

BEGIN;

DO $check$
BEGIN
    IF NOT to_tsvector('simple', 'Дневник') @@ plainto_tsquery('simple', 'дневник') THEN
        RAISE EXCEPTION 'Database locale cannot search Cyrillic text. Restore into a Unicode-aware cluster before deploying.';
    END IF;
END
$check$;

SELECT 'CREATE ROLE olea_app'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'olea_app')
\gexec
SELECT 'CREATE ROLE olea_migrator'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'olea_migrator')
\gexec

SELECT format(
    'ALTER ROLE olea_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'app_password'
) \gexec
SELECT format(
    'ALTER ROLE olea_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'migration_password'
) \gexec

REVOKE ALL ON DATABASE olea FROM PUBLIC;
GRANT CONNECT ON DATABASE olea TO olea_app, olea_migrator;
ALTER ROLE olea_app IN DATABASE olea SET statement_timeout = '8s';
ALTER ROLE olea_app IN DATABASE olea SET lock_timeout = '2s';
ALTER ROLE olea_app IN DATABASE olea SET idle_in_transaction_session_timeout = '15s';
ALTER ROLE olea_migrator IN DATABASE olea SET lock_timeout = '5s';
ALTER ROLE olea_migrator IN DATABASE olea SET statement_timeout = '20min';
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO olea_app;
GRANT USAGE, CREATE ON SCHEMA public TO olea_migrator;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Existing installations used the bootstrap role for Alembic. Transfer
-- application objects without changing ownership of the database or extensions.
SELECT format('ALTER TABLE %I.%I OWNER TO olea_migrator', n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
  AND c.relowner = 'olea'::regrole
  AND NOT EXISTS (
      SELECT FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e'
  )
\gexec

SELECT format(
    'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I.%I TO olea_app',
    n.nspname, c.relname
)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
  AND c.relowner = 'olea_migrator'::regrole AND c.relname <> 'alembic_version'
\gexec

GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO olea_app;
ALTER DEFAULT PRIVILEGES FOR ROLE olea_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO olea_app;
ALTER DEFAULT PRIVILEGES FOR ROLE olea_migrator IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO olea_app;

COMMIT;
