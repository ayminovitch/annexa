#!/bin/bash
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$APP_DB_PASSWORD" <<-'SQL'
	CREATE EXTENSION IF NOT EXISTS vector;
	SELECT format('CREATE ROLE annexa_app LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS', :'app_password')
	WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'annexa_app') \gexec
	SELECT format('GRANT CONNECT ON DATABASE %I TO annexa_app', current_database()) \gexec
	GRANT USAGE ON SCHEMA public TO annexa_app;
	ALTER DEFAULT PRIVILEGES IN SCHEMA public
	  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO annexa_app;
SQL
