"""Run: python -m ticket_app --status open --limit 2."""

import argparse
import json
from pathlib import Path

from .service import list_tickets

parser = argparse.ArgumentParser(description="本地工单查询")
parser.add_argument("--status")
parser.add_argument("--offset", type=int, default=0)
parser.add_argument("--limit", type=int, default=20)
args = parser.parse_args()
data = json.loads((Path(__file__).resolve().parent.parent / "data/tickets.json").read_text(encoding="utf-8"))
print(json.dumps(list_tickets(data, status=args.status, offset=args.offset, limit=args.limit), ensure_ascii=False))
