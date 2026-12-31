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
           if not k.startswith(("PG", "COMPOSE_", "MIGRATION_DB_", "POSTGRES_", "LEGACY_", "PYTHONPATH"))}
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
                src.execute("DELETE FROM customers WHERE customer_id='CI_TEMP'")
                module("migration.ingestion.bronze")
                check(db.execute(latest).fetchone(), ("SUCCESS",14,114378,0,0,1,114378))
                check(db.execute("SELECT count(*) FROM bronze.customers_current WHERE customer_id='CI_TEMP'").fetchone(), (0,))
        print("PASS: bootstrap, API, full load, replay, quality, profiling, insert, update, delete")
    finally:
        compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="nool-ci-") as tmp:
        run(Path(tmp))
