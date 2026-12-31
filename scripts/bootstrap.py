"""Provision the project with python -m scripts.bootstrap."""
import psycopg
from psycopg import sql

from config.paths import EXTRACTS_DIR, LEGACY_SCHEMA, migration_sql_files
from config.settings import bootstrap_settings
from scripts.catalog import load_catalog


def connect(env, database):
    return psycopg.connect(
        host="127.0.0.1",
        port=env.get("POSTGRES_PORT") or "5434",
        dbname=database,
        user=env["POSTGRES_USER"],
        password=env["POSTGRES_PASSWORD"],
        autocommit=True,
    )


def main():
    env = bootstrap_settings()
    with connect(env, 'postgres') as admin:
        q=admin.execute
        if not q("select 1 from pg_roles where rolname='legacy_user'").fetchone():
            q('create role legacy_user login')
        for role,key in [('legacy_user','LEGACY_PASSWORD'),('migration_user','MIGRATION_DB_PASSWORD')]:
            q(sql.SQL('alter role {} password {}').format(sql.Identifier(role),sql.Literal(env[key])))
        if not q("select 1 from pg_database where datname='legacy_db'").fetchone():
            q("create database legacy_db")
        q("revoke all on database legacy_db from public")
        q("grant connect on database legacy_db to legacy_user,migration_user")
    with connect(env, 'migration_db') as db,db.transaction():
        db.execute('set local role migration_user')
        for schema in ('mapping','odoo_ready','reconciliation'):
            db.execute('reset role')
            db.execute(f'create schema if not exists {schema} authorization migration_user')
            db.execute('set local role migration_user')
        for path in migration_sql_files():
            db.execute(path.read_text())
        db.execute('grant usage on schema silver to extract_user')
        db.execute('grant select on all tables in schema silver to extract_user')
        db.execute('alter default privileges in schema silver grant select on tables to extract_user')
    with connect(env, 'postgres') as db: db.execute('grant connect on database migration_db to extract_user')
    with connect(env, 'legacy_db') as db,db.transaction():
        q=db.execute
        q('revoke create on schema public from public')
        q(LEGACY_SCHEMA.read_text())
        q('create table if not exists public.seed_history (dataset text primary key, installed_at timestamptz default now())')
        tables='customers products suppliers materials purchase_orders purchase_lines production_orders sales_orders sales_lines invoices inventory_movements'.split()
        q('lock table seed_history in exclusive mode')
        if not q("select 1 from seed_history where dataset='nool_2025'").fetchone():
            if any(q(f'select 1 from {t} limit 1').fetchone() for t in tables):
                raise RuntimeError('Existing legacy data found. Seed cancelled.')
            for t in tables:
                with (EXTRACTS_DIR / f'{t}.csv').open('rb') as f, db.cursor() as cur:
                    with cur.copy(f'copy {t} from stdin with (format csv,header true)') as cp:
                        while block:=f.read(65536): cp.write(block)
                if t not in tables[:4]:
                    key=q(f'select * from {t} limit 0').description[0].name
                    q(f"select setval(pg_get_serial_sequence('{t}','{key}'),max({key})) from {t}")
                print('Loaded',t)
            q("insert into seed_history(dataset) values ('nool_2025')")
        q('grant usage on schema public to legacy_user,migration_user')
        q('grant select on '+','.join(tables)+' to legacy_user,migration_user')
        q('grant insert on sales_orders,sales_lines,invoices,production_orders,inventory_movements to legacy_user')
        q('grant usage on all sequences in schema public to legacy_user')
    with connect(env, 'legacy_db') as db: load_catalog(db)
    print('Database provisioning complete')


if __name__ == "__main__":
    main()
