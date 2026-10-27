# Copyright (c) 2026 OceanBase.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Observe the public unlabelled sample; this does not produce quality scores."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import sys
from pathlib import Path


async def observe(sample_path: Path) -> dict[str, object]:
    payload = await asyncio.to_thread(sample_path.read_bytes)
    sample = json.loads(payload)
    runner_path = sample_path.parents[2] / "acceptance" / "runner.py"
    spec = importlib.util.spec_from_file_location("public_evidence_runner", runner_path)
    if spec is None or spec.loader is None:
        raise ValueError("runner")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    cases = [
        {
            "case_id": f"public-{query['id']}-{budget}-{'selection' if selection else 'ordinary'}",
            "query": query["text"],
            "documents": [{"id": row["id"], "text": row["title"] + " " + row["text"]} for row in sample["documents"]],
            "max_bytes": budget,
            "selection": selection,
        }
        for query in sample["queries"]
        for budget in (1400, 1800)
        for selection in (False, True)
    ]
    observations = await runner.evaluate(cases)
    return {
        "public_sample_sha256": hashlib.sha256(payload).hexdigest(),
        "queries": len(sample["queries"]),
        "documents": len(sample["documents"]),
        "runs": len(cases),
        "quality_metrics": None,
        "quality_note": "No evidence labels or intervals are present in the public sample.",
        "observations": observations,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(observe(Path(sys.argv[1]))), ensure_ascii=False, indent=2))
