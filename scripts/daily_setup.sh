set -euo pipefail
umask 077
if [[ ! -f .credentials/generator ]]; then
  key=$(openssl rand -hex 32)
  docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d odoo_sim' <<SQL
CREATE ROLE nool_generator LOGIN PASSWORD '$key';
SQL
  echo "GENERATOR_PASSWORD=$key" >.credentials/generator
fi
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d odoo_sim' <<'SQL'
BEGIN;
GRANT CONNECT ON DATABASE odoo_sim TO nool_generator;
GRANT USAGE ON SCHEMA odoo_sim,factory,sim_control,governance TO nool_generator;
GRANT SELECT ON ALL TABLES IN SCHEMA odoo_sim,factory,sim_control TO nool_generator;
GRANT INSERT ON odoo_sim.purchase_order,odoo_sim.purchase_order_line,odoo_sim.sale_order,odoo_sim.sale_order_line,odoo_sim.account_move,odoo_sim.account_move_line,odoo_sim.stock_move,odoo_sim.stock_quant,sim_control.balance,sim_control.days,factory.production,factory.consumption,factory.textile_purchase,factory.textile_move,factory.outbox TO nool_generator;
GRANT UPDATE(quantity,as_of) ON odoo_sim.stock_quant TO nool_generator;
GRANT UPDATE(qty) ON factory.textile_stock TO nool_generator;
CREATE TABLE IF NOT EXISTS governance.generation_runs(
 run uuid primary key, airflow_run text, finished timestamptz default clock_timestamp(), actor text default session_user,
 start_day date, closed_through date, days_added integer, status text, checks jsonb, revision text, error_type text);
ALTER TABLE governance.nool_events ADD COLUMN IF NOT EXISTS generation_run uuid DEFAULT NULL;
ALTER TABLE governance.nool_events ALTER COLUMN generation_run SET DEFAULT nullif(current_setting('nool.generation_run',true),'')::uuid;
GRANT INSERT ON governance.generation_runs TO nool_generator;
GRANT SELECT ON governance.generation_runs TO nool_pipeline;
GRANT SELECT(eid,generation_run) ON governance.nool_events TO nool_generator;
COMMIT;
SQL
