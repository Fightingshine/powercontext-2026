"""Download the local Chinese embedding model (bge-small-zh-v1.5 ONNX).

The app runs fully offline; this script only fetches the model once.
Default source: ModelScope mirror (Xenova/bge-small-zh-v1.5).
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import MODEL_DIR  # noqa: E402

FILES = [
    "onnx/model_quantized.onnx",
    "tokenizer.json",
    "tokenizer_config.json",
    "config.json",
    "special_tokens_map.json",
]
MODELSCOPE = (
    "https://www.modelscope.cn/api/v1/models/Xenova/bge-small-zh-v1.5/repo"
    "?Revision=master&FilePath="
)
MIN_BYTES = {
    "onnx/model_quantized.onnx": 1_000_000,
    "tokenizer.json": 10_000,
}


def download(url: str, target: Path, timeout: int) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 RecallCoach"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read()
    if len(data) < MIN_BYTES.get(target.name, 100) or data.startswith(b'{"Code"'):
        raise RuntimeError(f"下载内容异常（{len(data)} 字节），请稍后重试")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    model_dir: Path = args.model_dir
    print(f"目标目录：{model_dir}")
    for relative in FILES:
        target = model_dir / Path(relative).name
        minimum = MIN_BYTES.get(relative, 100)
        if target.exists() and target.stat().st_size >= minimum:
            print(f"[skip] {target.name} 已存在（{target.stat().st_size} 字节）")
            continue
        url = MODELSCOPE + relative
        print(f"[get ] {relative}")
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                download(url, target, args.timeout)
                print(f"[ok  ] {target.name} {target.stat().st_size} 字节")
                last_error = None
                break
            except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
                last_error = exc
                print(f"       第 {attempt} 次失败：{exc}")
                time.sleep(2)
        if last_error is not None:
            print(
                "\n下载失败。可改用 Hugging Face 镜像手动下载：\n"
                "  huggingface-cli download Xenova/bge-small-zh-v1.5 --local-dir <本目录>\n"
                f"并确保存在：{', '.join(Path(item).name for item in FILES)}\n",
                file=sys.stderr,
            )
            return 1
    print("模型准备完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
