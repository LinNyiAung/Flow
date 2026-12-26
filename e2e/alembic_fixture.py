"""The one way an e2e suite runs Alembic against the e2e database."""
import os
import subprocess
import sys

import stubenv

ATTEMPTS = 3


def run_alembic(*args):
    """Run an Alembic command against the e2e database -> (ok, its whole output).

    The stubbed server keeps running its scheduled jobs on the same database, and a job that writes entries and then a
    repeat or a budget can deadlock with a migration that locks those tables the other way round. Postgres then cancels
    one of the two. A command is one transaction (env.py), so a cancelled one changed nothing and is run again; any
    other failure is returned at once."""
    for attempt in range(1, ATTEMPTS + 1):
        p = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", *args], capture_output=True, text=True,
                           cwd=stubenv.BACKEND, env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=300)
        out = p.stdout + p.stderr
        if p.returncode == 0 or "deadlock detected" not in out or attempt == ATTEMPTS:
            return p.returncode == 0, out
        print(f"[INFO] alembic {' '.join(args)}: deadlock with the running server, trying again", flush=True)
