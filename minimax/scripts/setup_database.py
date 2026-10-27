"""Create private local settings and start only this task's seekdb service."""

import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
path = ROOT / ".env"
if not path.exists():
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(
            "SEEKDB_HOST=127.0.0.1\nSEEKDB_PORT=28814\nSEEKDB_USER=root\n"
            f"SEEKDB_PASSWORD={secrets.token_urlsafe(32)}\nSEEKDB_DATABASE=minimax_sdd\n"
        )
subprocess.run(["docker", "compose", "up", "-d", "--wait", "--wait-timeout", "180"], cwd=ROOT, check=True)
