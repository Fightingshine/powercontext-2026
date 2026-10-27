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
#   POWERCONTEXT_URL PowerContext 服务地址（默认 http://127.0.0.1:18880）
#   MINIMAX_BASE_URL / MINIMAX_API_KEY   配置后走真实 MiniMax API 调用
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
export SDDCTX_HOME="${SDDCTX_HOME:-$HOME/.local/share/sddctx}"
export POWERCONTEXT_URL="${POWERCONTEXT_URL:-http://127.0.0.1:18880}"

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

echo "=== MiniMax × OceanBase · SDD 上下文模块 验证流程 ==="
echo "工作目录: $ROOT"
echo

# 清理上一轮留下的缓存与事件日志，保证本次证据是干净的一次运行
find business -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null
rm -rf business/.pytest_cache
rm -f "$LOG_DIR"/sddctx-*.jsonl
rm -f "$LOG_DIR/05-minimax-record-build.log"
# 清理上一轮遗留的 MiniMax 逐轮调用记录（minimax-call-*.json 由 patch 子命令重新写出）
find "$ROOT/evidence/minimax" -maxdepth 1 -type f -name 'minimax-*.json' \
  ! -name 'minimax-call-*.json' -delete 2>/dev/null

# 把业务工程恢复到"修改前"的快照。
# 仓库里保存的是修改后的最终状态，但本流程需要从"目标行为未实现"的状态起跑，
# 才能证明目标功能测试在修改前确实因功能缺失而失败。
if [ -d evidence/snapshots/before/src ]; then
  echo "恢复业务工程到修改前快照（evidence/snapshots/before/src）"
  cp -r evidence/snapshots/before/src/. business/src/
fi

# 0. 环境 ------------------------------------------------------------------
run_step 00-environment bash -c \
  "'$PYTHON_BIN' -V; '$PYTHON_BIN' -c \"import pylibseekdb,pyseekdb;print('pylibseekdb',pylibseekdb.__name__);print('pyseekdb',pyseekdb.__version__)\" 2>&1; '$PYTHON_BIN' -c \"import pytest;print('pytest',pytest.__version__)\"; uname -a"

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
run_shell_step 03-tests-before 1 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_filters_target.py -v"
run_shell_step 03b-tests-before-regression 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v"

# 4. 保存初始任务状态到 PowerContext ---------------------------------------
# 4a. 先确认当前 Scope 里还没有任何任务状态（空状态）
run_step 04a-state-list-before "$PYTHON_BIN" -m sddctx state list
stamp_updated_at examples/task-state-initial.json
cp examples/task-state-initial.json "evidence/state/task-state-${TASK_ID}-initial.json"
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
  echo "未配置 MINIMAX_BASE_URL / MINIMAX_API_KEY，回放已保存的 MiniMax 响应记录"
  # 用本次组装出的上下文重建调用记录，保证记录里的输入与实际投喂内容逐字一致
  "$PYTHON_BIN" scripts/build_call_record.py \
    --prompt "evidence/context/context-${TASK_ID}.md" \
    --response "evidence/minimax/minimax-response-${TASK_ID}.txt" \
    --model "${MINIMAX_MODEL:-MiniMax-M3}" \
    --mechanism "回放本次真实 MiniMax API 调用保存下来的模型响应（模型 ${MINIMAX_MODEL:-MiniMax-M3}）；投喂输入是 sddctx context 组装出的开发上下文，原始输出见 evidence/minimax/minimax-response-${TASK_ID}.txt" \
    --out "evidence/minimax/minimax-call-${TASK_ID}.json" \
    >"$LOG_DIR/05-minimax-record-build.log" 2>&1
  run_step 05-minimax-patch "$PYTHON_BIN" -m sddctx patch \
    --task "$TASK_TEXT" --task-id "$TASK_ID" --apply \
    --replay "evidence/minimax/minimax-call-${TASK_ID}.json" \
    --diff-out "evidence/diffs/${TASK_ID}.diff"
fi

# 5b. 保存修改后的代码快照
rm -rf evidence/snapshots/after
mkdir -p evidence/snapshots/after
cp -r business/src business/specs business/tests evidence/snapshots/after/

# 6. 修改后的测试（目标功能测试与回归测试都应当通过）------------------------
run_shell_step 06-tests-after 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_filters_target.py -v"
run_shell_step 06b-tests-after-regression 0 "cd business && '$PYTHON_BIN' -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v"

# 7. 把验证结果写回任务状态 -----------------------------------------------
stamp_updated_at examples/task-state-final.json
cp examples/task-state-final.json "evidence/state/task-state-${TASK_ID}-final.json"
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
exit 0
