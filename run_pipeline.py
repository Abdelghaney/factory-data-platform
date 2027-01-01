"""Run the NOOL migration from Bronze through Odoo review on Ubuntu."""
import fcntl
import subprocess
import sys
from time import monotonic

from config.paths import LOGS_DIR, ROOT_DIR

STAGES = (
    ("Bronze", "migration.ingestion.bronze"),
    ("Quality", "migration.quality.quality"),
    ("Silver", "migration.silver.run"),
    ("Odoo review", "migration.odoo.run"),
)


def main():
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    # Hold the lock between stages too. The OS releases it when the process exits.
    with (LOGS_DIR / "migration.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another migration is running in this workspace.", file=sys.stderr)
            return 1

        started = monotonic()
        for name, module in STAGES:
            print(f"Starting {name}", flush=True)
            stage_start = monotonic()
            result = subprocess.run([sys.executable, "-u", "-m", module], cwd=ROOT_DIR)
            if result.returncode:
                print(f"{name} failed (exit {result.returncode}). Pipeline stopped.", file=sys.stderr)
                return 1
            print(f"{name} succeeded in {monotonic() - stage_start:.1f}s", flush=True)

        print(f"Migration succeeded in {monotonic() - started:.1f}s")
        return 0


if __name__ == "__main__":
    sys.exit(main())
