"""Ingest the bundled sample course notes into seekdb."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import SAMPLES_DIR  # noqa: E402
from app.ingest import load_sample_files  # noqa: E402
from app.seekdb_store import StudyStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--fresh", action="store_true", help="先清空知识集合")
    args = parser.parse_args()

    store = StudyStore(db_path=args.db) if args.db else StudyStore()
    if args.fresh:
        store.reset()
    imported = []
    for material in load_sample_files(SAMPLES_DIR):
        count = store.upsert_documents(
            str(material["course"]), str(material["source"]), material["chunks"]
        )
        imported.append({"course": material["course"], "chunks": count})
    print(json.dumps({"ok": True, "imported": imported, "stats": store.stats()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
