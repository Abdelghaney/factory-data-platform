\set ON_ERROR_STOP on

CREATE DATABASE migration_db;

CREATE DATABASE odoo_db;

CREATE DATABASE factory_dw;

CREATE DATABASE airflow_db;

REVOKE ALL ON DATABASE migration_db FROM PUBLIC;

REVOKE ALL ON DATABASE odoo_db FROM PUBLIC;

REVOKE ALL ON DATABASE factory_dw FROM PUBLIC;

REVOKE ALL ON DATABASE airflow_db FROM PUBLIC;

GRANT CONNECT ON DATABASE migration_db
TO migration_user;

GRANT CONNECT ON DATABASE odoo_db
TO odoo_user;

GRANT CONNECT ON DATABASE airflow_db
TO airflow_user;

GRANT CONNECT ON DATABASE factory_dw
TO extract_user, dbt_user, bi_user;

GRANT TEMPORARY ON DATABASE migration_db
TO migration_user;

GRANT TEMPORARY ON DATABASE factory_dw
TO extract_user, dbt_user;

GRANT TEMPORARY ON DATABASE odoo_db
TO odoo_user;

GRANT TEMPORARY ON DATABASE airflow_db
TO airflow_user;