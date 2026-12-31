"""Resolve repository paths without changing the working directory."""
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT_DIR / ".env"
DATA_DIR = ROOT_DIR / "data"
NOOL_DIR = DATA_DIR / "nool"
EXCEL_DIR = NOOL_DIR / "Excel"
EXTRACTS_DIR = NOOL_DIR / "extracts"
CATALOG_DIR = NOOL_DIR / "catalog"
PROFILING_DIR = DATA_DIR / "profiling"
LOGS_DIR = ROOT_DIR / "logs"
LEGACY_DIR = ROOT_DIR / "legacy"
LEGACY_SCHEMA = LEGACY_DIR / "schema.sql"
MIGRATION_DIR = ROOT_DIR / "migration"
SQL_DIR = MIGRATION_DIR / "sql"
QUALITY_SQL = MIGRATION_DIR / "quality" / "quality.sql"


def migration_sql_files():
    """Keep the same ordered audit migrations for bootstrap and ingestion."""
    return sorted(SQL_DIR.glob("0[123]_*.sql"))
