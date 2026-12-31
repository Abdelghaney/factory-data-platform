"""Read host configuration only when a command needs it."""
import os

from dotenv import dotenv_values

from .paths import ENV_FILE


def bootstrap_settings():
    """Provisioning uses the local Compose file's credentials."""
    env = dotenv_values(ENV_FILE)
    required = ("POSTGRES_USER", "POSTGRES_PASSWORD", "MIGRATION_DB_PASSWORD", "LEGACY_PASSWORD")
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise ValueError("Missing .env settings: " + ", ".join(missing))
    return env


def migration_settings(database=None):
    """Use migration_user for both reads and writes. Shell overrides win."""
    env = {**dotenv_values(ENV_FILE), **os.environ}
    return {
        "host": env["MIGRATION_DB_HOST"],
        "port": int(env["MIGRATION_DB_PORT"]),
        "dbname": database or env["MIGRATION_DB_NAME"],
        "user": env["MIGRATION_DB_USER"],
        "password": env["MIGRATION_DB_PASSWORD"],
        "connect_timeout": 10,
    }
