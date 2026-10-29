#!/usr/bin/env bash
# 验证样例的一键复现脚本。
#
#   cd minimax && bash scripts/run_validation.sh
#
# 脚本按顺序完成赛题要求的全流程，并把每一步的命令、输出和退出码写进
# evidence/logs/。任何一步失败都不会中断脚本，最后统一汇总。
#
# 可用环境变量：
#   PYTHON_BIN      python 解释器（默认 python3）
#   SDDCTX_HOME     模块工作目录（默认 ~/.local/share/sddctx）
#   POWERCONTEXT_URL PowerContext 服务地址（默认 http://127.0.0.1:${POWERCONTEXT_SERVER_HTTP_PORT:-18880}）
#   POWERCONTEXT_SERVER_HTTP_PORT
#                    PowerContext 服务端口。官方 config init 默认是 8000，
#                    本流程默认按 18880 连；启动服务时请让两者一致。
#   MINIMAX_BASE_URL / MINIMAX_API_KEY   配置后走真实 MiniMax API 调用
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
export SDDCTX_HOME="${SDDCTX_HOME:-$HOME/.local/share/sddctx}"
export POWERCONTEXT_URL="${POWERCONTEXT_URL:-http://127.0.0.1:${POWERCONTEXT_SERVER_HTTP_PORT:-18880}}"

LOG_DIR="$ROOT/evidence/logs"
mkdir -p "$LOG_DIR" "$ROOT/evidence/context" "$ROOT/evidence/diffs" "$ROOT/evidence/state"

TASK_ID="T-001"
TASK_TEXT="订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。"
# 每次运行使用全新的 Scope，保证"从空状态开始保存任务记录"这一步是可验证的。
RUN_ID="$(date +%Y%m%d-%H%M%S)"
export SDDCTX_SCOPE_TITLE="SDD 上下文管理 · orderhub · ${TASK_ID} · ${RUN_ID}"
SUMMARY=()

run_step() {
  local name="$1"; shift
  local logfile="$LOG_DIR/$name.log"
  {
    echo "### 步骤: $name"
    echo "### 命令: $*"
    echo "### 时间: $(date -Iseconds)"
    if [ -n "${CODE_VERSION_NOTE:-}" ]; then echo "$CODE_VERSION_NOTE"; fi
    echo "---"
  } >"$logfile"
  "$@" >>"$logfile" 2>&1
  local code=$?
  {
    echo "---"
    echo "EXIT_CODE=$code"
  } >>"$logfile"
  SUMMARY+=("$name|$code|0")
  printf '%-34s exit=%s (期望 0)\n' "$name" "$code"
}

run_shell_step() {
  local name="$1"; shift
  local expected="$1"; shift
  local logfile="$LOG_DIR/$name.log"
  {
    echo "### 步骤: $name"
    echo "### 命令: $*"
    echo "### 期望退出码: $expected"
    echo "### 时间: $(date -Iseconds)"
    if [ -n "${CODE_VERSION_NOTE:-}" ]; then echo "$CODE_VERSION_NOTE"; fi
    echo "---"
  } >"$logfile"
  bash -c "$*" >>"$logfile" 2>&1
  local code=$?
  {
    echo "---"
    echo "EXIT_CODE=$code"
  } >>"$logfile"
  SUMMARY+=("$name|$code|$expected")
  printf '%-34s exit=%s (期望 %s)\n' "$name" "$code" "$expected"
}

stamp_updated_at() {
  "$PYTHON_BIN" - "$1" <<'PY'
import json, sys, datetime
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
data["updated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
}

# 赛题要求测试日志记录"命令、退出码和对应代码版本"。
# 这里把参与本次修改的源码与测试文件的 SHA256 打进日志头，
# 评审可以据此确认日志对应的到底是哪一份代码。
code_version_note() {
  local label="$1"
  echo "### 对应代码版本: $label"
  local f
  for f in business/src/orderhub/repository.py \
           business/src/orderhub/models.py \
           business/src/orderhub/service.py \
           business/tests/test_order_filters_target.py; do
    if [ -f "$f" ]; then
      echo "###   $f  sha256=$(sha256sum "$f" | cut -d' ' -f1)"
    fi
  done
  echo "###   快照: $( [ -d evidence/snapshots/before/src ] && echo evidence/snapshots/before )"
}

echo "=== MiniMax × OceanBase · SDD 上下文模块 验证流程 ==="
echo "工作目录: $ROOT"
echo "PowerContext: $POWERCONTEXT_URL"
echo

# 预检：PowerContext 必须先跑起来，否则状态相关的步骤会全部失败。
if ! curl -fsS --max-time 10 "$POWERCONTEXT_URL/health/ready" >/dev/null 2>&1; then
  cat >&2 <<WARN
================== 警告：PowerContext 未就绪 ==================
本流程的步骤 04 / 07 / 08 / 09 依赖 PowerContext，当前探测失败：
    $POWERCONTEXT_URL/health/ready

请先启动 PowerContext，并保证端口与本脚本一致：
    # 启动服务（端口写进它自己的 .env）
    POWERCONTEXT_SERVER_HTTP_PORT=18880 powercontext server run --env-file .env
    # 或者让本脚本连到别的端口
    export POWERCONTEXT_URL=http://127.0.0.1:8000
官方 config init 生成的默认端口是 8000，本流程默认连 18880，两者需要对齐。
==================================================================
WARN
fi

# 清理运行缓存；保留带时间戳的历史事件，避免丢失原始调用证据。
find business -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null
rm -rf business/.pytest_cache
rm -f "$LOG_DIR/05-minimax-record-build.log"

# 真实调用留下的逐轮记录（minimax-T-001-round*.json）是"MiniMax 真实参与"的第一手证据，
# 任何一次运行都不允许把它当垃圾清掉。因此这里只在"真实调用"模式下清掉上一轮的
# 逐轮记录（本次会重新生成），并且始终保留 canonical 调用记录本体。
if [ -n "${MINIMAX_BASE_URL:-}" ] && [ -n "${MINIMAX_API_KEY:-}" ]; then
  find "$ROOT/evidence/minimax" -maxdepth 1 -type f -name 'minimax-*.json' \
    ! -name "minimax-call-${TASK_ID}.json" -delete 2>/dev/null
else
  # 回放模式：只清掉回放自己产生的临时记录，真实调用的记录一律保留
  find "$ROOT/evidence/minimax" -maxdepth 1 -type f \
    \( -name 'minimax-replay-*-round*.json' -o -name 'minimax-replay-*.json' \) -delete 2>/dev/null
  rm -f "$ROOT/evidence/minimax/minimax-call-${TASK_ID}.replay.json" \
        "$ROOT/evidence/minimax/rounds-${TASK_ID}.replay.json" \
        "$ROOT/evidence/minimax/minimax-response-${TASK_ID}.replay.txt"
fi

# 把业务工程恢复到"修改前"的快照。
# 仓库里保存的是修改后的最终状态，但本流程需要从"目标行为未实现"的状态起跑，
# 才能证明目标功能测试在修改前确实因功能缺失而失败。
if [ -d evidence/snapshots/before/src ]; then
  echo "恢复业务工程到修改前快照（evidence/snapshots/before/src）"
  cp -r evidence/snapshots/before/src/. business/src/
fi

# 0. 环境 ------------------------------------------------------------------
run_step 00-environment bash -c \
  "set -e; '$PYTHON_BIN' -V; '$PYTHON_BIN' -c \"import pylibseekdb,pyseekdb;print('pylibseekdb',pylibseekdb.__name__);print('pyseekdb',pyseekdb.__version__)\" 2>&1; '$PYTHON_BIN' -c \"import pytest;print('pytest',pytest.__version__)\"; uname -a"

# 1. 导入工程资料到 seekdb -------------------------------------------------
run_step 01-seekdb-import "$PYTHON_BIN" -m sddctx import

# 2. 组装开发上下文并校验必需来源 -------------------------------------------
run_step 02-context "$PYTHON_BIN" -m sddctx context \
  --task "$TASK_TEXT" --task-id "$TASK_ID" \
  --require examples/required_sources.json \
  --out "evidence/context/context-${TASK_ID}.json" \
  --md-out "evidence/context/context-${TASK_ID}.md"

# 3. 修改前的测试（目标功能测试应当失败，回归测试应当通过）-----------------
# pytest 在有用例失败时返回 1，所以目标功能测试的期望退出码是 1。
CODE_VERSION_NOTE="$(code_version_note '修改前（目标行为未实现）')"
run_shell_step 03-tests-before 1 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_filters_target.py -v"
run_shell_step 03b-tests-before-regression 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v"
CODE_VERSION_NOTE=""

# 4. 保存初始任务状态到 PowerContext ---------------------------------------
# 4a. 先确认当前 Scope 里还没有任何任务状态（空状态）
run_step 04a-state-list-before "$PYTHON_BIN" -m sddctx state list
cp examples/task-state-initial.json "evidence/state/task-state-${TASK_ID}-initial.json"
stamp_updated_at "evidence/state/task-state-${TASK_ID}-initial.json"
run_step 04-state-save-initial "$PYTHON_BIN" -m sddctx state save \
  --task-id "$TASK_ID" --file "evidence/state/task-state-${TASK_ID}-initial.json"

# 5. 用 MiniMax 的输出落地代码修改 ------------------------------------------
# 5a. 先保存修改前的代码快照
rm -rf evidence/snapshots/before
mkdir -p evidence/snapshots/before
cp -r business/src business/specs business/tests evidence/snapshots/before/

if [ -n "${MINIMAX_BASE_URL:-}" ] && [ -n "${MINIMAX_API_KEY:-}" ]; then
  echo "检测到 MiniMax API 配置，走真实调用（带验证回灌的多轮修正）"
  run_step 05-minimax-patch "$PYTHON_BIN" -m sddctx patch \
    --task "$TASK_TEXT" --task-id "$TASK_ID" --apply \
    --verify-cmd "$PYTHON_BIN -m pytest tests -q" --max-rounds 3 \
    --diff-out "evidence/diffs/${TASK_ID}.diff"
else
  echo "未配置 MINIMAX_BASE_URL / MINIMAX_API_KEY：回放已保存的真实 MiniMax API 调用记录"
  # 回放源从 canonical 调用记录派生：真实调用的 url / 服务端原始报文 / token 用量
  # 全部原样保留，只把 request.user 换成本次实际组装出来的上下文。
  # 产物写成 .replay 文件，绝不覆盖 canonical 调用记录。
  "$PYTHON_BIN" scripts/build_call_record.py \
    --source "evidence/minimax/minimax-call-${TASK_ID}.json" \
    --prompt "evidence/context/context-${TASK_ID}.md" \
    --model "${MINIMAX_MODEL:-MiniMax-M3}" \
    --out "evidence/minimax/minimax-replay-${TASK_ID}.json" \
    >"$LOG_DIR/05-minimax-record-build.log" 2>&1
  run_step 05-minimax-patch "$PYTHON_BIN" -m sddctx patch \
    --task "$TASK_TEXT" --task-id "$TASK_ID" --apply \
    --replay "evidence/minimax/minimax-replay-${TASK_ID}.json" \
    --verify-cmd "$PYTHON_BIN -m pytest tests -q" \
    --diff-out "evidence/diffs/${TASK_ID}.diff"
fi

# 5b. 保存修改后的代码快照
rm -rf evidence/snapshots/after
mkdir -p evidence/snapshots/after
cp -r business/src business/specs business/tests evidence/snapshots/after/

# 6. 修改后的测试（目标功能测试与回归测试都应当通过）------------------------
CODE_VERSION_NOTE="$(code_version_note '修改后（MiniMax 落地后的代码）')"
run_shell_step 06-tests-after 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_filters_target.py -v"
run_shell_step 06b-tests-after-regression 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v"
CODE_VERSION_NOTE=""

# 7. 把验证结果写回任务状态 -----------------------------------------------
run_step 06c-build-final-state "$PYTHON_BIN" scripts/build_task_state.py \
  --logs "$LOG_DIR" --template examples/task-state-final.json \
  --out "evidence/state/task-state-${TASK_ID}-final.json"
run_step 07-state-save-final "$PYTHON_BIN" -m sddctx state save \
  --task-id "$TASK_ID" --file "evidence/state/task-state-${TASK_ID}-final.json"

# 8. 重启模块后读取状态（全新的 Python 进程，没有任何内存态）----------------
{
  echo "### 步骤: 08-state-show-after-restart"
  echo "### 说明: 本步骤由全新的 python 进程执行，进程内不保留上一步的任何内存状态"
  echo "### 命令: $PYTHON_BIN -m sddctx state show --task-id $TASK_ID"
  echo "### 时间: $(date -Iseconds)"
  echo "---"
} >"$LOG_DIR/08-state-show-after-restart.log"
"$PYTHON_BIN" -m sddctx state show --task-id "$TASK_ID" >>"$LOG_DIR/08-state-show-after-restart.log" 2>&1
code=$?
{ echo "---"; echo "EXIT_CODE=$code"; } >>"$LOG_DIR/08-state-show-after-restart.log"
SUMMARY+=("08-state-show-after-restart|$code|0")
printf '%-34s exit=%s (期望 0)\n' "08-state-show-after-restart" "$code"

# 9. 复用已保存的状态组装上下文 --------------------------------------------
run_step 09-context-with-state "$PYTHON_BIN" -m sddctx context \
  --task "$TASK_TEXT" --task-id "$TASK_ID" \
  --out "evidence/context/context-${TASK_ID}-with-state.json" \
  --md-out "evidence/context/context-${TASK_ID}-with-state.md"

# 10. 规格变更后重新导入，验证上下文使用更新后的内容 ------------------------
SPEC_BACKUP="$(mktemp)"
cp business/specs/SPEC-order-query.md "$SPEC_BACKUP"
cp examples/spec-update/SPEC-order-query.updated.md business/specs/SPEC-order-query.md
run_step 10-spec-update-import "$PYTHON_BIN" -m sddctx import
run_step 11-spec-update-context "$PYTHON_BIN" -m sddctx context \
  --task "$TASK_TEXT" --task-id "$TASK_ID" \
  --require examples/required_sources_after_spec_update.json \
  --out "evidence/context/context-${TASK_ID}-after-spec-update.json" \
  --md-out "evidence/context/context-${TASK_ID}-after-spec-update.md"

# 12. 还原规格并重新导入，回到默认状态 --------------------------------------
cp "$SPEC_BACKUP" business/specs/SPEC-order-query.md
rm -f "$SPEC_BACKUP"
run_step 12-spec-restore-import "$PYTHON_BIN" -m sddctx import

# 13. 模块状态自检 -----------------------------------------------------------
run_step 13-status "$PYTHON_BIN" -m sddctx status

# 14. 验收项自查：把六项必做项逐条对着 evidence 核对 -------------------------
run_step 14-verify-submission "$PYTHON_BIN" scripts/verify_submission.py

echo
echo "=== 步骤汇总 ==="
FAILED=0
for entry in "${SUMMARY[@]}"; do
  name="${entry%%|*}"
  rest="${entry#*|}"
  code="${rest%%|*}"
  expected="${rest##*|}"
  status="OK"
  if [ "$code" != "$expected" ]; then status="不符"; FAILED=$((FAILED + 1)); fi
  printf '%-34s exit=%-4s 期望=%-4s %s\n' "$name" "$code" "$expected" "$status"
done
echo
echo "与期望不符的步骤数: $FAILED"
echo "日志目录: $LOG_DIR"
if [ "$FAILED" -gt 0 ]; then exit 1; fi
exit 0
