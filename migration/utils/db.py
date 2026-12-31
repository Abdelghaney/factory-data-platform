"""Shared connections for migration and read-only source queries."""
import psycopg

from config.settings import migration_settings


def get_connection(database=None):
    return psycopg.connect(**migration_settings(database))


if __name__ == "__main__":
    with get_connection() as conn:
        print(conn.execute("SELECT current_database(), current_user").fetchone())
