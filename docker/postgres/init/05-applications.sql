\set ON_ERROR_STOP on

\connect odoo_db

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

GRANT USAGE, CREATE ON SCHEMA public
TO odoo_user;


\connect airflow_db

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

GRANT USAGE, CREATE ON SCHEMA public
TO airflow_user;