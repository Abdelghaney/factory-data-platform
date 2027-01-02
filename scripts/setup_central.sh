set -euo pipefail
umask 077
mkdir -p .credentials
if ! grep -q '^.venv-airflow/' .gitignore; then printf '\n.venv-airflow/\n.airflow-local/\n' >> .gitignore; fi
admin(){ docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' sh "$1"; }
if [ ! -s .credentials/nool ]; then
 key=$(openssl rand -hex 28)
 echo "NOOL_PASSWORD=$key" > .credentials/nool
 admin factory_dw <<SQL
BEGIN;
CREATE ROLE nool_pipeline LOGIN PASSWORD '$key';
GRANT CONNECT ON DATABASE factory_dw,odoo_sim TO nool_pipeline;
CREATE SCHEMA nool AUTHORIZATION nool_pipeline;
COMMIT;
SQL
fi
if ! admin odoo_sim -At <<<"select 1" >/dev/null; then exit 1; fi
if ! admin odoo_sim <<<"select to_regnamespace('factory') is not null" | grep -q '^ t'; then
 docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d factory_operations_sim -n factory -O -x' | { echo 'BEGIN; SET ROLE migration_user;'; cat; echo 'COMMIT;'; } | admin odoo_sim > logs/nool-import.log
fi
.venv/bin/python -m scripts.central_setup
admin odoo_sim <<'SQL'
GRANT USAGE ON SCHEMA odoo_sim,factory,sim_control,governance TO nool_pipeline;
GRANT SELECT ON ALL TABLES IN SCHEMA odoo_sim,factory,sim_control TO nool_pipeline;
GRANT SELECT ON governance.nool_events,governance.nool_sources TO nool_pipeline;
SQL
