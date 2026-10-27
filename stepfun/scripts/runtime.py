"""Start/stop the dedicated local contest database without touching other projects."""
from pathlib import Path
import secrets
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[1]
env = ROOT / '.env'
if not env.exists():
    env.write_text('SEEKDB_HOST=127.0.0.1\nSEEKDB_PORT=28813\nSEEKDB_USER=root\nSEEKDB_DATABASE=stepfun_local_lens\nSEEKDB_PASSWORD='+secrets.token_hex(24)+'\nPORT=8790\n')
    env.chmod(0o600)
action = sys.argv[1] if len(sys.argv) > 1 else 'up'
if action not in ('up', 'stop'):
    raise SystemExit('usage: runtime.py up|stop')
args = ['up', '-d', '--wait', '--wait-timeout', '300'] if action == 'up' else ['stop']
subprocess.run(['docker', 'compose', '-p', 'oceanbase2026-stepfun', '--env-file', str(env), '-f', str(ROOT/'compose.yaml'), *args], check=True, cwd=ROOT)
