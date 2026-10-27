# MiniMax SDD 工程上下文模块

当前完成上下文模块、可运行工单样例和测试。使用真实 seekdb 存储、查询规格/代码/测试，使用固定版本 PowerContext 保存并在新进程复用任务状态。**没有调用 MiniMax，没有推送或正式提测，也没有正式成绩。** `sample/reference_after/service.py` 是手写测试参考，不能作为 MiniMax 使用证明。

官方题目为[规有所依——面向软件持续演进的 SDD 上下文管理系统](https://oceanbase.yuque.com/org-wiki-obtech-vh7w9r/hc3pio/qlqnoryzrs7gtqbw)，2026-10-28 核验：六项必做全部通过得 20 分，任一项未通过得 0 分。此目录基于官方生态基线 `d647275` 的后继提交 `0571abedff3ffe1d98cbf49496e48fedd2f448a4`，开发分支为 `feat/minimax-context`。

## 安装和运行

需要 Python 3.12、uv、Docker Compose。首次安装需要下载公开依赖；模块、测试和状态存取不需要模型密钥。macOS Apple Silicon 与 Linux 均可运行 Python 模块；数据库使用官方 seekdb 镜像。

在本目录执行：

```bash
uv sync --frozen --python 3.12
uv run --frozen python scripts/setup_database.py
uv run --frozen sdd-context init-db
uv run --frozen sdd-context import --project sample/project
uv run --frozen sdd-context context --project sample/project --task sample/project/task.json
```

`setup_database.py` 生成权限为 0600 的本地 `.env`，仅启动 Compose 项目 `oceanbase2026-minimax`，绑定 `127.0.0.1:28814`。该实例及数据卷独立于 Dify、StepFun 和 seekdb 内核题。已有 `.env` 不会被覆盖。数据库密码不写入日志或交付材料。也可复制 `.env.example` 配置已有数据库，跳过容器启动步骤。

固定依赖：PowerContext 官方提交 `9db1753434162c0aa7c9f1189a1722e617880a52`（安装版本 1.2.0）、PyMySQL 1.2.0、pytest 9.1.1；所有传递依赖及哈希见 `uv.lock`。数据库镜像按 `compose.yaml` 中的 SHA256 固定。未修改 PowerContext 产品源码。

## 一次完整的无模型验收

```bash
# 27 项模块测试，包含真实 seekdb 测试；不设置变量时会明确跳过数据库测试
RUN_SEEKDB_TESTS=1 uv run --frozen pytest -q

# CLI 完整流程：真实 SQL、空状态写入、新进程读取、后续上下文复用、规格更新
# 同时生成修改前后样例快照、固定测试日志、代码差异和 SHA256
uv run --frozen python scripts/verify_context.py

# 只验证固定的业务样例；无需数据库或模型
uv run --frozen python scripts/verify_sample.py

uv run --frozen ruff check src scripts tests sample
uv run --frozen ruff format --check src scripts tests sample
```

两个样例脚本默认在 `.runtime/` 创建独立运行目录，不修改 `sample/project`，不依赖先前数据库内容。可以通过 `--output` 指定一个尚不存在的目录。原始记录见 [本地验收结果](evidence/local-context/summary.json)和[业务测试结果](evidence/local-context/sample-tests/summary.json)。失败时脚本返回非零退出码并保留日志。

## 验证任务、输入与预期输出

业务工程位于 `sample/project/`，可执行：

```bash
PYTHONPATH=sample/project uv run --frozen python -m ticket_app --status open --limit 2
```

任务是将 `list_tickets` 的单状态筛选扩展为逗号分隔的多状态筛选，只修改 `ticket_app/service.py`。例如 `open,done` 返回 ID `1,2,4,5,6`；筛选后 `offset=1,limit=2` 返回 `2,4`。需去除空白、去重，拒绝空片段和未知状态，保留单状态、无筛选、分页、排序及输入不变等行为。

| 输入 | 内容 |
| --- | --- |
| `project.json` | 工程标识和 spec/code/test 来源清单；可替换为其他小型工程 |
| `task.json` | `task_id`、`description`、`query`；query 控制 SQL 关键词检索 |
| `specs/tickets.md` | TICKET-1—4 当前有效规格，按二级标题形成条目 |
| `data/tickets.json` | 六条初始工单，随工程完整交付 |
| `tests/test_target.py` | 16 项目标测试，基线 7 失败/9 通过 |
| `tests/test_regression.py` | 14 项兼容性测试，修改前后全部通过 |
| `sample/expected_context.json` | 样例上下文必须包含的规格、代码和测试来源 |

输出为 JSON，包含任务、当前工程快照、SQL 查询及参数、选中来源的文件/符号/行号/内容/文件哈希、PowerContext 状态及精确引用、由保存状态得到的 `next_actions`。`model_execution.status=not_called` 明确表示未执行模型调用。

## CLI 与状态复用

```bash
uv run --frozen sdd-context inventory --project sample/project
uv run --frozen sdd-context state-read --project sample/project --task-id ticket-multi-status
uv run --frozen sdd-context state-save --project sample/project --task-id ticket-multi-status --record record.json
uv run --frozen sdd-context context --project sample/project --task sample/project/task.json > .runtime/minimax-context.json
```

`record.json` 格式为：

```json
{
  "done": ["已经实际完成的事项"],
  "todo": ["尚待完成的事项"],
  "verification": []
}
```

有验证结果时，每条 `verification` 包含实际 `command` 参数数组、整数 `exit_code`、对应代码快照的 `code_sha256`。完整实测样例由 `verify_context.py` 自动生成，见 `evidence/local-context/observed-record.json`。手动填写的状态仅表示操作者提交的记录，不自动构成测试通过证明。

默认状态目录为 `.runtime/state`，可用 `--state-dir` 指定新的空目录。状态通过 PowerContext Runtime 的 Scope/Memory API 写入 SQLite，不使用自制 JSON 文件替代 PowerContext。工程与任务的联合标识隔离不同任务；读取最新 Memory 条目。上下文会使用读取到的待办事项，而不只是展示已保存状态。

## 规格更新与重置

修改工程来源后，先执行 `import`，再执行 `context`。未重新导入的变更会被拒绝，防止给开发助手提供过时内容。导入以事务替换整个工程快照，已移除的来源和规格条目不会残留。

`verify_context.py` 在独立工程副本中把 `sample/spec_update/tickets.md` 作为新规格重新导入，证实 limit 上限从 100 更新为 50。**该流程只验证规格变更检索；当前业务目标测试和参考实现仍对应原始上限 100 的规格。** 样例脚本不会将新规格误算为已完成的代码修改。

重跑样例时使用新输出目录即可得到空状态、新工程标识和相同初始数据。普通开发若要恢复原始工程资料，重新导入未被脚本修改的 `sample/project`；若要从空任务状态开始，使用新的 `--state-dir`。`docker compose stop` 可以停止本题数据库并保留数据卷。

## MiniMax 阶段尚待完成

本阶段仅导出可供开发助手使用的上下文，尚未实现模型请求适配器。后续配置凭据后：

1. 在原始规格与单状态工程上重新导出上下文，将任务、规格、代码、测试和初始数据提供给 MiniMax。
2. 保存实际模型标识、请求上下文、响应、用量和代码生成/修改记录，不保存密钥或模型私有思维链。
3. 将真实返回的 `service.py` 交给 `verify_sample.py --candidate /实际路径/service.py`，沿用同一组目标和回归测试。
4. 核对 MiniMax 记录与实际补丁，保存测试结果到 PowerContext，再重启验证复用。补齐真实 Agent 接入代码后才具备整题提测条件。

外部 `--candidate` 的来源默认标记为 `external_candidate_unverified`，测试通过不会自动证明其来自 MiniMax。手写参考实现始终标记为 `handwritten_reference`。

## 范围与限制

模块面向小型、显式声明来源的工程。采用 SQL 关键词匹配和确定性排序，没有 embedding、语义检索或性能提升承诺；中文查询需要匹配来源中的词组。每文件不超过 128 KiB，每类最多选取 8 条，完整 JSON 默认为 64000 bytes；缺少任何必需类别或超出预算均明确报错，不悄悄截断证据。样例包含 4 条规格、3 个代码/数据来源和 2 个测试来源。

工程资料和模型上下文可能包含不可信内容，应作为资料处理。本模块不执行工程里的任意命令；样例验证器只在本地运行交付的固定测试，不是公共代码执行服务。复用开源依赖的来源与版本见 [技术说明](TECHNICAL_NOTE.md)。
