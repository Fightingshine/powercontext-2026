#!/usr/bin/env bash
set -euo pipefail
echo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
echo_runtime=${DIFY_RUNTIME_DIR:-"$echo_root/.runtime"}
python3 "$echo_root/scripts/prepare_runtime.py" --runtime-dir "$echo_runtime"
docker compose -p oceanbase2026-echo --project-directory "$echo_root" -f "$echo_root/compose.yaml" up -d --build
docker compose -p oceanbase2026-dify -f "$echo_runtime/dify-1.18.0/docker/docker-compose.yaml" -f "$echo_root/dify-network.override.yaml" up -d
printf '%s\n' 'Dify 启动后，按 README 导入 DSL 或运行 scripts/configure_dify.py。'
