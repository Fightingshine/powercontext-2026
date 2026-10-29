# 验证样例：订单列表按渠道筛选（任务编号 T-001）

本样例覆盖赛题"二、题目内容"的全部要求：导入资料 → 选出资料形成上下文 →
交给 MiniMax 改代码 → 跑功能与回归测试 → 保存状态并在模块重启后复用。

一键执行：`cd minimax && bash scripts/run_validation.sh`

> **前置条件**：PowerContext 必须已经在跑，且端口与模块一致。
> 官方 `powercontext config init` 默认端口是 **8000**，本模块默认连 **18880**；
> 请把服务端的 `POWERCONTEXT_SERVER_HTTP_PORT` 改成 18880，
> 或导出 `POWERCONTEXT_URL=http://127.0.0.1:8000`。
> 脚本启动时会探测 `/health/ready`，连不上会打印带修复方法的警告。

---

## 一、任务描述

> 订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；
> 与状态、客户等筛选条件按 AND 组合。

对应到代码：`OrderRepository.list_orders` 需要新增 `channel` 过滤参数。

**要改什么**：给 `OrderRepository.list_orders` 增加渠道筛选能力。

**哪些原有行为必须保持**（来自既有规格与回归测试）：

1. 不传任何筛选条件时返回全部订单（SPEC-Q-001 相关）。
2. 默认排序仍是 `created_at` 倒序（SPEC-Q-001）。
3. `status` 过滤行为不变（SPEC-Q-002）。
4. `customer_id` 过滤行为不变（回归测试 `test_order_repository_regression.py`）。
5. 订单履约的状态流转、金额用整数分等行为完全不受影响（回归测试 `test_order_service_regression.py`）。

## 二、有效规格

来源：`business/specs/SPEC-order-query.md`（`business/specs/SPEC-order-lifecycle.md` 同样会被导入，
但约束的是 `OrderService.advance`，与本任务无关，因此不在上下文中）。

| 编号 | 规则 | 相关符号 | 相关测试 |
| --- | --- | --- | --- |
| SPEC-Q-001 | 未显式指定排序时，按 `created_at` 倒序返回 | `OrderRepository.list_orders` | `tests/test_order_repository_regression.py` |
| SPEC-Q-002 | 支持 `status` 过滤；`status` 为 None 时不过滤 | `OrderRepository.list_orders` | `tests/test_order_repository_regression.py` |
| SPEC-Q-003 | 必须支持 `channel` 过滤；未提供时返回全部渠道的订单 | `OrderRepository.list_orders` | `tests/test_order_filters_target.py` |
| SPEC-Q-004 | `channel` 比较前去空白并转小写；空字符串或仅空白等价于未提供 | `OrderRepository.list_orders` | `tests/test_order_filters_target.py` |
| SPEC-Q-005 | `status`、`customer_id`、`channel` 按 AND 组合 | `OrderRepository.list_orders` | `tests/test_order_filters_target.py` |

## 三、初始数据

`business/data/seed_orders.json`，6 条订单，由 `tests/conftest.py` 的 `load_orders` 读入：

| order_id | customer_id | channel | status | amount_cents | created_at |
| --- | --- | --- | --- | --- | --- |
| O-1001 | C-1 | app | paid | 12900 | 2026-03-01T10:00:00 |
| O-1002 | C-1 | web | created | 5900 | 2026-03-02T10:00:00 |
| O-1003 | C-2 | app | paid | 24900 | 2026-03-03T10:00:00 |
| O-1004 | C-2 | mini_program | shipped | 3300 | 2026-03-04T10:00:00 |
| O-1005 | C-3 | web | completed | 8800 | 2026-03-05T10:00:00 |
| O-1006 | C-3 | open_api | cancelled | 1500 | 2026-03-06T10:00:00 |

## 四、测试集合（修改前后完全一致）

**目标功能测试** `business/tests/test_order_filters_target.py`（6 条，修改前应失败）：

| 用例 | 断言 |
| --- | --- |
| `test_list_orders_filters_by_channel` | `channel="app"` → `["O-1003", "O-1001"]` |
| `test_list_orders_channel_filter_normalizes_value` | `channel="  APP  "` → 同上（SPEC-Q-004 归一化） |
| `test_list_orders_channel_filter_combines_with_status` | `channel="app", status="paid"` → 2 条；`status="created"` → 0 条（SPEC-Q-005） |
| `test_list_orders_channel_filter_combines_with_customer` | `channel="app", customer_id="C-2"` → `["O-1003"]`（SPEC-Q-005） |
| `test_list_orders_empty_channel_means_no_filter` | `channel=""` 与 `channel="   "` → 全部 6 条（SPEC-Q-004） |
| `test_list_orders_unknown_channel_returns_empty` | `channel="offline"` → 0 条 |

**相关回归测试**（修改前后都应通过）：
`test_order_repository_regression.py`（7 条）+ `test_order_service_regression.py`（7 条）。

> 验收方核对的重点：**同一组目标功能测试在修改前因目标行为未实现而失败，修改后全部通过；
> 相关回归测试也全部通过**。测试文件在本次提交中没有被改动。

## 五、操作步骤与预期结果

### 步骤 1 · 导入工程资料到 seekdb

```bash
python -m sddctx import
```

**预期**：退出码 0，输出 `written: 53`，`by_kind = {spec: 8, code: 17, test: 28}`，
`spec_ids` 列出 8 个规格编号。日志：`evidence/logs/01-seekdb-import.log`。

### 步骤 2 · 组装开发上下文并校验必需来源

```bash
python -m sddctx context \
  --task "订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。" \
  --task-id T-001 \
  --require examples/required_sources.json \
  --out evidence/context/context-T-001.json \
  --md-out evidence/context/context-T-001.md
```

**预期**：退出码 0（`--require` 校验通过）。上下文里必须能定位到：

* 规格：`SPEC-Q-001` ~ `SPEC-Q-005`（`examples/required_sources.json` 列出的必需项一条不少）；
* 代码：`OrderRepository.list_orders`，文件 `src/orderhub/repository.py`，带行号；
  另含同文件的其余定义与模块头部（`<module>`，含 docstring 与 import）；
* 测试：`tests/test_order_filters_target.py`，带行号；
* 任务状态：此时尚无记录，输出"暂无该任务的状态记录"。

本次组装出的规模是 **规格 5 条 / 代码 8 条 / 测试 15 条**，
每条都带"命中方式"（如"规格条目声明的『相关符号』"）。

> 规格与测试的条数是稳定的；代码条目里的"补充候选"数量依赖 seekdb HNSW 的**近似**排序，
> 不同构建版本可能相差 1 条（如代码 8 条或 9 条）。
> 这不影响判定：`--require` 指定的必需来源在任何环境下都命中。
> 这里的条数是**本次运行的实测值**，不是硬性期望。

产出：`evidence/context/context-T-001.json`（结构化）与 `evidence/context/context-T-001.md`（投喂给模型的原文）。
日志：`evidence/logs/02-context.log`，其中逐条记录了本次用到的 SQL。

### 步骤 3 · 修改前跑测试

```bash
cd business
python -m pytest tests/test_order_filters_target.py -v            # 期望退出码 1
python -m pytest tests/test_order_repository_regression.py \
                 tests/test_order_service_regression.py -v         # 期望退出码 0
```

**预期**：目标功能测试 **6 failed**，失败原因是
`TypeError: OrderRepository.list_orders() got an unexpected keyword argument 'channel'`
——目标行为确实未实现，**不是**缺依赖、无法启动之类的环境错误；
回归测试 **14 passed**。
日志：`evidence/logs/03-tests-before.log`、`03b-tests-before-regression.log`。

### 步骤 4 · 保存任务状态，并在模块重启后读取

```bash
python -m sddctx state list            # 空状态：[]
python -m sddctx state save --task-id T-001 --file evidence/state/task-state-T-001-initial.json
# —— 这里是"重启模块"：下面这条命令由一个全新的 Python 进程执行 ——
python -m sddctx state show --task-id T-001
```

**预期**：

* 首次 `state list` 返回 `[]`（从空状态开始）；
* `state save` 返回 `scope_id` 与写入的 `records`；
* `state show` 在**新进程**里读回了该任务的 `done` / `todo` / `validation`，
  说明状态保存在 PowerContext 服务端而不是本地文件。

日志：`evidence/logs/04a-state-list-before.log`、`04-state-save-initial.log`、
`08-state-show-after-restart.log`。

### 步骤 5 · 交给 MiniMax 完成代码修改

```bash
# 有 API Key 时：真实调用（本次作品的实际路径）
#   Anthropic 协议：POST {MINIMAX_BASE_URL}/messages，请求头 x-api-key
MINIMAX_BASE_URL=https://api.minimaxi.com/anthropic/v1 \
MINIMAX_API_KEY=<Key> MINIMAX_MODEL=MiniMax-M3 MINIMAX_API_STYLE=anthropic \
  python -m sddctx patch --task "<任务描述>" --task-id T-001 --apply \
  --verify-cmd "python -m pytest tests -q" --max-rounds 3 \
  --diff-out evidence/diffs/T-001.diff

# 无 API Key 时：回放已保存的调用记录（落地结果完全一致）
python -m sddctx patch --task "<任务描述>" --task-id T-001 --apply \
  --replay evidence/minimax/minimax-call-T-001.json \
  --diff-out evidence/diffs/T-001.diff
```

**预期**：退出码 0；只有 `src/orderhub/repository.py` 被修改，测试文件零改动；
产出 `evidence/diffs/T-001.diff`。

`--verify-cmd` 打开时会进入**"生成 → 验证 → 修正"多轮闭环**：
落地补丁后执行验证命令，未通过就把失败输出回灌给模型，
并把改过的代码重新导入索引、重新组装上下文，再改一轮（最多 `--max-rounds` 轮）。

原始 MiniMax 开发记录实际跑了 2 轮；修复分支本次复验回放最终一轮的响应：

| 轮次 | 验证退出码 | 结果 |
| --- | --- | --- |
| 1 | **1** | 5 failed, 15 passed（模型误用 `order.channel.value`，`AttributeError`） |
| 2 | 0 | 20 passed |

本次回放日志：`evidence/logs/05-minimax-patch.log`。
逐轮记录：`evidence/minimax/rounds-T-001.json`、
`evidence/minimax/minimax-T-001-round<N>-<时间戳>.json`。
完整调用记录（投喂的上下文 + 模型原始输出 + 服务端原始报文）：
`evidence/minimax/minimax-call-T-001.json`；
最终一轮的模型输出：`evidence/minimax/minimax-response-T-001.txt`。

### 步骤 6 · 修改后跑测试

```bash
cd business
python -m pytest tests/test_order_filters_target.py -v            # 期望退出码 0
python -m pytest tests/test_order_repository_regression.py \
                 tests/test_order_service_regression.py -v         # 期望退出码 0
```

**预期**：目标功能测试 **6 passed**，回归测试 **14 passed**。
日志：`evidence/logs/06-tests-after.log`、`06b-tests-after-regression.log`。

### 步骤 7 · 把验证结果写回任务状态并复用

```bash
python scripts/build_task_state.py --logs evidence/logs \
  --template examples/task-state-final.json --out evidence/state/task-state-T-001-final.json
python -m sddctx state save --task-id T-001 --file evidence/state/task-state-T-001-final.json
python -m sddctx context --task "<任务描述>" --task-id T-001 \
  --out evidence/context/context-T-001-with-state.json \
  --md-out evidence/context/context-T-001-with-state.md
```

**预期**：新上下文的"任务状态"一节显示已完成事项、待办事项（全部通过时为空）和两条
来自本轮日志的验证结果（目标 6 条、合并回归 14 条），并附上 PowerContext 准备的历史上下文。
同一份上下文中的 `OrderRepository.list_orders` 应与 `business/src/` 当前源码一致，
包含 `channel` 参数且使用 `order.channel`；不得仍含第一轮错误的 `order.channel.value`。
产出：`evidence/context/context-T-001-with-state.md`。

### 步骤 8 · 规格变更后重新导入（验证"不是固定答案"）

```bash
cp examples/spec-update/SPEC-order-query.updated.md business/specs/SPEC-order-query.md
python -m sddctx import
python -m sddctx context --task "<任务描述>" --task-id T-001 \
  --require examples/required_sources_after_spec_update.json \
  --out evidence/context/context-T-001-after-spec-update.json \
  --md-out evidence/context/context-T-001-after-spec-update.md
```

**预期**：退出码 0，且上下文里

* `SPEC-Q-003` 的规则变成更新后的表述
  （"……当 `channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。"）；
* 新增的 `SPEC-Q-006`（渠道筛选与排序的先后关系）出现在上下文里。

产出：`evidence/context/context-T-001-after-spec-update.md`。
日志：`evidence/logs/10-spec-update-import.log`、`11-spec-update-context.log`。

## 六、重置方法

```bash
# 1) 还原规格（样例第 8 步改了它）
git checkout -- minimax/business/specs/SPEC-order-query.md
# 或手动把 examples/spec-update/SPEC-order-query.updated.md 覆盖回去的反向操作：
# cp <原始 SPEC-order-query.md> business/specs/SPEC-order-query.md

# 2) 清空本地索引与 scope 缓存
python -m sddctx reset

# 3) 重新导入并重跑全流程
python -m sddctx import
bash scripts/run_validation.sh
```

`scripts/run_validation.sh` 的第 12 步会自动还原规格并重新导入，
因此重复执行该脚本不会让工作区停留在"规格已更新"的状态。

远端 PowerContext 的 Scope 不会被 `reset` 删除（每次运行使用带时间戳的新 Scope，
便于从空状态开始）。如需清理远端 Scope，请在 PowerContext Dashboard 中操作。

## 七、验收项自查

| 赛题验收项 | 本样例的对应步骤 | 证据 |
| --- | --- | --- |
| 能够运行 | 全部步骤 | `evidence/logs/` |
| MiniMax 实际参与 | 步骤 5 | `evidence/minimax/minimax-call-T-001.json`（含真实 API 报文与多轮过程）、`evidence/minimax/rounds-T-001.json`、`evidence/diffs/T-001.diff` |
| 上下文正确 | 步骤 2、步骤 8 | `evidence/context/*.md`、`examples/required_sources*.json` |
| 数据库实际参与 | 步骤 1、步骤 2 | `evidence/logs/01-*.log`、`02-context.log`（含真实 SQL） |
| 状态能够复用 | 步骤 4、步骤 7 | `evidence/logs/08-*.log`、`evidence/context/context-T-001-with-state.md` |
| 代码修改有效 | 步骤 3、步骤 6 | `evidence/logs/03-*.log`、`06-*.log` |
