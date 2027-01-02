"""End-to-end checks against the checked-in training snapshot, never the local DB."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import psycopg

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"Expected {expected!r}, got {actual!r}")


def run(work):
    project = "nool-ci-" + secrets.token_hex(6)
    port = free_port()
    web = free_port()
    while web == port:
        web = free_port()
    password = secrets.token_hex(24)
    settings = dict(POSTGRES_USER="ci_admin", POSTGRES_DB="postgres",
                    POSTGRES_PASSWORD=password, POSTGRES_PORT=port, LEGACY_PORT=web,
                    MIGRATION_DB_HOST="127.0.0.1", MIGRATION_DB_PORT=port,
                    MIGRATION_DB_NAME="migration_db", MIGRATION_DB_USER="migration_user",
                    MIGRATION_DB_PASSWORD=secrets.token_hex(24), LEGACY_PASSWORD=secrets.token_hex(24))
    env = {k:v for k,v in os.environ.items()
           if not k.startswith(("PG", "COMPOSE_", "MIGRATION_DB_", "POSTGRES_", "LEGACY_", "ODOO_", "PYTHONPATH"))}
    for folder in ("config", "scripts", "migration", "legacy", "docker", "data_profiling",
                   "data/nool/Excel", "data/nool/extracts", "data/nool/catalog"):
        shutil.copytree(ROOT/folder, work/folder, ignore=shutil.ignore_patterns("__pycache__", ".env"))
    shutil.copy(ROOT/"docker-compose.yml", work)
    (work/".env").write_text("".join(f"{k}={v}\n" for k,v in settings.items()))

    def cmd(*args):
        subprocess.run(args, cwd=work, env=env, check=True)

    def module(name):
        cmd(sys.executable, "-m", name)

    def compose(*args):
        cmd("docker", "compose", "-p", project, *args)

    def connect(name):
        return psycopg.connect(host="127.0.0.1", port=port, dbname=name,
                               user="ci_admin", password=password, autocommit=True)

    try:
        compose("up", "-d", "--wait", "postgres")
        module("scripts.bootstrap")
        compose("up", "-d", "--build", "--wait", "legacy")
        cmd("curl", "--retry", "8", "--retry-all-errors", "--retry-delay", "1",
            "--fail", "-sS", "-o", "/dev/null", f"http://127.0.0.1:{web}/")
        with urlopen(f"http://127.0.0.1:{web}/info", timeout=15) as response:
            check(len(json.load(response)["tables"]), 11)
        with connect("migration_db") as db:
            latest = """SELECT status,datasets,source_rows,inserted,updated,deleted,unchanged
                        FROM audit.summary ORDER BY started_at DESC LIMIT 1"""
            module("migration.ingestion.bronze")
            check(db.execute(latest).fetchone(), ("SUCCESS",14,114378,114378,0,0,0))
            module("migration.ingestion.bronze")
            check(db.execute(latest).fetchone(), ("SUCCESS",14,114378,0,0,0,114378))
            module("migration.quality.quality")
            counts = dict(db.execute("SELECT decision,count(*) FROM audit.dq_current GROUP BY 1"))
            check(counts, dict(READY=114302, REVIEW=30, REJECT=6, DUPLICATE=10, OVERLAP=30))
            for inserted, unchanged in [(4746, 0), (0, 4746)]:
                module("migration.silver.run")
                check(db.execute("""
                    SELECT inserted, updated, unchanged, ready, review
                    FROM audit.customer_publications ORDER BY publication_id DESC LIMIT 1
                """).fetchone(), (inserted, 0, unchanged, 4724, 22))
            module("migration.odoo.run")
            check(db.execute("SELECT count(*) FROM odoo_ready.products").fetchone(), (434,))
            check(db.execute("SELECT external_id,error FROM audit.odoo_errors").fetchall(),
                  [("nool.product_PRD257", "V-P2_PRICE_REVIEW")])
            check(db.execute("SELECT records FROM odoo_ready.pending_approval WHERE scope='Field sales'").fetchone(), (195,))
            check(db.execute("SELECT count(*) FROM odoo_ready.purchase_orders").fetchone(), (730,))
            check(db.execute("SELECT count(*) FROM silver.purchase_orders WHERE is_active").fetchone(), (16985,))
            check(db.execute("SELECT count(*) FROM audit.migration_approvals WHERE status='APPROVED'").fetchone(), (8,))
            check(db.execute("SELECT decision_id FROM audit.migration_approvals WHERE status='PENDING'").fetchall(), [("D8",)])
            check(db.execute("SELECT sum(inventory_quantity) FROM odoo_ready.opening_stock").fetchone(), (27370,))
            check(len(list((work/"data/odoo_export/approved").glob("*.csv"))), 4)
            check(list((work/"data/odoo_export").rglob("*textile*.csv")), [])
            check(list((work/"data/odoo_export").glob("*.csv")), [])
            check(db.execute("SELECT count(*) FROM audit.odoo_exports WHERE file_name LIKE 'pending_approval/%'").fetchone(), (15,))
            check(db.execute("""
                SELECT count(*), count(*) FILTER (WHERE city_source='EXCEL'),
                       count(*) FILTER (WHERE quality_status='REVIEW' AND city IS NULL)
                FROM silver.customers WHERE is_active AND source_system='NOOL'
            """).fetchone(), (4746, 12, 22))
            check(db.execute("""
                SELECT count(*),sum(source_rows),sum(active_rows),sum(excluded_rows),sum(changed_rows)
                FROM audit.silver_publications GROUP BY publication_id
                ORDER BY max(published_at) DESC LIMIT 1
            """).fetchone(), (14,114378,114332,46,0))
            check(db.execute("""
                SELECT documents,net_egp FROM reconciliation.sales_net WHERE source_system='EXCEL'
            """).fetchone(), (195,305890))
            check(db.execute("""
                SELECT count(*),sum(variance),sum(abs(variance))
                FROM reconciliation.stock_variance WHERE variance<>0
            """).fetchone(), (8,4,20))
            check(db.execute("""
                SELECT sum(line_total_egp)=(SELECT sum(subtotal_egp) FROM silver.invoices WHERE is_active)
                FROM silver.sales_lines WHERE is_active
            """).fetchone(), (True,))
            module("data_profiling.profile_bronze")
            report = json.loads((work/"data/profiling/profile.json").read_text())
            check((len(report["tables"]), len(report["columns"]), str(report["external_net"])),
                  (14,65,"305890"))
            check((work/"data/profiling/bronze.html").stat().st_size > 0, True)
            with connect("legacy_db") as src:
                src.execute("INSERT INTO customers VALUES ('CI_TEMP','Example','Cairo','Retail')")
                src.execute("UPDATE customers SET city='CI_UPDATE' WHERE customer_id='C0001'")
                module("migration.ingestion.bronze")
                check(db.execute(latest).fetchone(), ("SUCCESS",14,114379,1,1,0,114377))
                check(db.execute("SELECT count(*) FROM audit.dq_current").fetchone(), (0,))
                module("migration.quality.quality")
                module("migration.silver.run")
                check(db.execute("""
                    SELECT count(*) FROM silver.customers WHERE customer_id='CI_TEMP' AND is_active
                """).fetchone(), (1,))
                check(db.execute("""
                    SELECT raw_city, city, quality_status FROM silver.customers WHERE customer_id='C0001'
                """).fetchone(), ("CI_UPDATE",None,"REVIEW"))
                src.execute("DELETE FROM customers WHERE customer_id='CI_TEMP'")
                module("migration.ingestion.bronze")
                check(db.execute(latest).fetchone(), ("SUCCESS",14,114378,0,0,1,114378))
                check(db.execute("SELECT count(*) FROM bronze.customers_current WHERE customer_id='CI_TEMP'").fetchone(), (0,))
                module("migration.quality.quality")
                module("migration.silver.run")
                check(db.execute("""
                    SELECT is_active FROM silver.customers WHERE customer_id='CI_TEMP'
                """).fetchone(), (False,))
        print("PASS: Silver, bootstrap, API, full load, replay, quality, profiling, insert, update, delete")
    finally:
        compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="nool-ci-") as tmp:
        run(Path(tmp))
