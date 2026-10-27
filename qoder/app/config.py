"""Runtime configuration for RecallCoach."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(
    os.environ.get(
        "RECALLCOACH_DATA",
        Path.home() / ".local/share/obobob/runtime/review-coach",
    )
).expanduser()
SEEKDB_DIR = Path(
    os.environ.get("RECALLCOACH_SEEKDB", DATA_DIR / "seekdb")
).expanduser()
MODEL_DIR = Path(
    os.environ.get("RECALLCOACH_MODEL", ROOT / "assets/models/bge-small-zh-v1.5")
).expanduser()
SAMPLES_DIR = ROOT / "data/samples"
POWERCONTEXT_URL = os.environ.get("POWERCONTEXT_URL", "http://127.0.0.1:18880").rstrip("/")

COLLECTION_NAME = "study_chunks"
EMBED_DIM = 512
CHUNK_MAX_CHARS = 420
CHUNK_OVERLAP = 60
