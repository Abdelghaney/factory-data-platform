\set ON_ERROR_STOP on

\connect migration_db

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA bronze
AUTHORIZATION migration_user;

CREATE SCHEMA silver
AUTHORIZATION migration_user;

CREATE SCHEMA quarantine
AUTHORIZATION migration_user;

CREATE SCHEMA audit
AUTHORIZATION migration_user;