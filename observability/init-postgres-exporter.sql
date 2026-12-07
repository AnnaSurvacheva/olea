\set ON_ERROR_STOP on
\getenv exporter_password POSTGRES_EXPORTER_PASSWORD

-- Scope password rotation to this session without logging the role statement.
SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET pg_stat_statements.track = 'none';

SELECT 'CREATE ROLE olea_metrics'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'olea_metrics') \gexec

ALTER ROLE olea_metrics WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS PASSWORD :'exporter_password';
GRANT CONNECT ON DATABASE olea TO olea_metrics;
GRANT pg_read_all_stats TO olea_metrics;
