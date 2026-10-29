# MiniMax SDD 工程上下文模块

已完成真实 MiniMax 代码修改及本地验收。工程资料实际存入 seekdb 并通过 SQL 查询构造上下文，任务状态由 PowerContext 保存并在新进程复用；MiniMax 生成的工单查询代码未经人工改写，已通过固定目标和回归测试。**尚未推送或正式提测，没有正式成绩。**

[官方题目](https://oceanbase.yuque.com/org-wiki-obtech-vh7w9r/hc3pio/qlqnoryzrs7gtqbw)于 2026-10-30 再次核验：六项必做全部通过得 20 分，任一项不通过得 0 分。当前实现覆盖该题面的本地验证流程，最终以平台实际评测为准。材料全部位于生态分支的 `minimax/`，开发分支为 `feat/minimax-context`，保留官方生态基线 `d647275` 历史。

## 已执行的真实验证

2026-10-30 使用国内站官方 Anthropic 兼容接口，模型 `MiniMax-M3.1-Flash`，实际响应标识 `0732b948e528cbbed89779fc9845eabb`。只发起一次成功的模型请求；后续使用保存的原始响应完成验证，没有再次生成或人工修改业务代码。

| 检查 | 实际结果 |
| --- | --- |
| 原始代码目标测试 | 16 项中 7 失败、9 通过；失败原因为尚未支持多状态筛选，非环境错误 |
| MiniMax 代码目标测试 | 16/16 通过 |
| 修改前后回归 | 两者均 14/14 通过 |
| 测试与初始数据 | 修改前后保持相同，未删除断言、跳过测试或修改预期 |
| 模型产物一致性 | 模型代码、保存文件、被测试代码的 SHA256 一致，无人工代码改写 |
| PowerContext | 从空状态开始，实际保存测试结果；三个不同进程保存、读取及构造后续上下文 |
| 规格更新 | 未重新导入时拒绝旧快照；重新导入后使用更新规格，见独立的规格变更样例 |
| 模块回归 | 43 项通过，其中 10 项使用真实 seekdb；新增模型客户端测试使用假密钥和模拟传输，不计作真实模型证明 |

模型接口报告 `input_tokens=4028`、`output_tokens=626`，另有 `cache_read_input_tokens=128`；输出计数包含思考 token。仅保存代码文本和用量等元数据，不保存模型私有思维链。

主要证据：

- [官方六项完整独立验收报告](evidence/acceptance-20261030/REPORT.md)：全新缓存、虚拟环境、数据库卷，21 步及六项 6/6

- [一页技术说明 PDF](output/pdf/MiniMax_技术说明.pdf)（已确认单页并检查渲染）

- [真实流程总结果](evidence/minimax-live-20261030/summary.json)
- [模型请求及实际上下文](evidence/minimax-live-20261030/model/request.json)
- [脱敏响应记录](evidence/minimax-live-20261030/model/response.json)
- [MiniMax 原始代码](evidence/minimax-live-20261030/model/service.py)与[实际代码差异](evidence/minimax-live-20261030/verification/code.diff)
- [响应到测试产物的哈希对应](evidence/minimax-live-20261030/provenance.json)
- [固定测试完整日志](evidence/minimax-live-20261030/verification/summary.json)
- [实际保存的状态](evidence/minimax-live-20261030/verified-record.json)与[新进程复用后的上下文](evidence/minimax-live-20261030/09-resumed-context.stdout.json)

`verification/summary.json` 中的 `external_candidate_unverified` 是通用业务测试器的来源标签。它只负责执行测试；上层真实流程通过请求、响应与产物哈希核对，将总结果标记为 `minimax_api`。不得只凭业务测试通过认定外部文件来自模型。

## 安装和数据库

需要 Python 3.12、uv 和 Docker Compose。首次安装需要下载公开依赖。在本目录执行：

```bash
uv sync --frozen --python 3.12
uv run --frozen python scripts/setup_database.py
uv run --frozen sdd-context init-db
```

`setup_database.py` 创建权限为 0600 的本地 `.env`，启动独立 Compose 项目 `oceanbase2026-minimax` 和数据卷，只绑定 `127.0.0.1:28814`；不会覆盖已有 `.env`。数据库配置也可按 `.env.example` 指向已有实例。`docker compose stop` 停止本题实例并保留数据，不影响其他题目。

固定依赖为 PowerContext 官方提交 `9db1753434162c0aa7c9f1189a1722e617880a52`（安装版本 1.2.0）、Anthropic SDK 2.3.0、PyMySQL 1.2.0、pytest 9.1.1；传递依赖和哈希见 `uv.lock`，数据库镜像按 `compose.yaml` 中的摘要固定。未修改 PowerContext 产品源码。

## 密钥配置与真实模型调用

国内站按[官方准备说明](https://platform.minimax.cn/docs/guides/quickstart-preparation)获取普通 API Key 或订阅 Key；实际可用资源取决于账户权益。文件配置如下，仅在首次创建时复制：

```bash
cp .env.minimax.example .env.minimax
chmod 600 .env.minimax
```

在 `.env.minimax` 的 `MINIMAX_API_KEY=` 后填写密钥。国内默认 `MINIMAX_BASE_URL=https://api.minimax.cn/anthropic`；国际站改为 `https://api.minimax.io/anthropic`，密钥和站点应对应。默认模型是 `MiniMax-M3.1-Flash`，生成上限 8192 token。变量有显式环境值时优先使用环境值。[官方接口说明](https://platform.minimax.cn/docs/api-reference/text-anthropic-api)

```bash
# 会发起一次真实模型请求并消耗账户资源；默认创建新的独立运行目录
uv run --frozen python scripts/run_minimax.py
```

该入口从原始工程及空状态开始，实际导入资料，确认原始功能失败，将检索出的上下文交给 MiniMax，检查纯代码子集后运行固定测试，再把真实结果保存到 PowerContext 并通过新进程复用。每次调用不自动重试，不用手写参考替换模型输出。

若已成功获得响应但后续验证中断，可在修正本地流程问题后继续同一运行目录，不发起新请求：

```bash
uv run --frozen python scripts/run_minimax.py --resume-generated --output /已有且尚未完成验证的运行目录
```

`.env`、`.env.minimax`、虚拟环境和运行时状态数据库均不纳入 Git。模型密钥不写入请求记录、代码或测试日志；无需修改 Claude 或其他开发工具的全局配置。

## 无需模型密钥的复核

评审可以检查已保存记录和实际生成代码，无需模型重新生成相同补丁：

```bash
# 离线核对请求、响应、原始代码、测试快照、JUnit 及 diff 的哈希对应关系
uv run --frozen python scripts/audit_minimax.py evidence/minimax-live-20261030

# 在新副本中重新执行相同的业务测试，不调用模型，不需要数据库
uv run --frozen python scripts/verify_sample.py --candidate evidence/minimax-live-20261030/model/service.py

# 模块及真实数据库回归
RUN_SEEKDB_TESTS=1 uv run --frozen pytest -q
uv run --frozen ruff check src scripts tests sample
uv run --frozen ruff format --check src scripts tests sample
```

审计检查记录内部及文件哈希的一致性，不提供平台签名或独立的服务端身份认证。真实模型参与的证据为本次实际请求、响应与对应代码修改过程。

## 官方六项独立复验入口

```bash
uv run --frozen python scripts/acceptance_check.py --output /一个尚不存在的验收输出目录
```

该入口从固定 Git 提交重新解包源码，在新的 uv 缓存及虚拟环境安装，启动独立 seekdb 容器和全新数据卷，复核已交付的真实模型记录，重跑固定测试，并通过直接 SQL 和原生 PowerContext SDK 独立核对实际存取。还会以独立规格内容变化检验重新导入，不只读取既有汇总中的 passed 标记。

需要 Git、Docker Compose 和下载依赖的网络权限；不复制真实配置或模型密钥，不调用模型。结束时仅清理本次自行创建的容器及数据卷，原始日志和报告保留在指定目录。源码、虚拟环境及缓存留在验收目录中，后续可继续检查。

## 工程样例、输入与上下文入口

`sample/project/` 保留未修改的单状态工程，供每次验证从相同基线开始。**已经完成修改、可直接运行的业务工程位于 `evidence/minimax-live-20261030/project/`。**

```bash
PYTHONPATH=evidence/minimax-live-20261030/project uv run --frozen python -m ticket_app --status open,done --offset 1 --limit 2
# 返回 id 为 2、4 的工单

uv run --frozen sdd-context import --project sample/project
uv run --frozen sdd-context context --project sample/project --task sample/project/task.json
uv run --frozen sdd-context inventory --project sample/project
```

任务是只修改 `ticket_app/service.py`，将单状态筛选扩展为逗号分隔的多状态并集，去除空白、去重，拒绝空片段或未知状态；保留无筛选、单状态、排序、分页和输入不变等原有行为。先筛选再分页。样例初始数据为 `data/tickets.json` 的六条工单。

`project.json` 声明 spec/code/test 来源；`task.json` 包含 `task_id`、`description`、`query`。有效规格按二级标题拆分为 TICKET-1—4，固定目标/回归测试分别位于 `tests/test_target.py`、`tests/test_regression.py`。`sample/expected_context.json` 列出上下文必须包含的规格、代码、初始数据与测试来源。

上下文输出为 JSON，包含任务、当前工程快照、实际 SQL 及非敏感参数、来源的路径/符号/行号/内容/文件哈希、PowerContext 状态和精确引用，以及使用恢复待办得到的 `next_actions`。`model_execution.status=not_called` 描述本次上下文选择操作本身没有调用模型；先前模型执行及验证结果保存在 `task_state`，完整任务的模型使用状态见真实流程总结果。

## 状态复用、规格变更与重置

```bash
uv run --frozen sdd-context state-read --project sample/project --task-id ticket-multi-status
uv run --frozen sdd-context state-save --project sample/project --task-id ticket-multi-status --record record.json
```

状态记录需要 `done`、`todo` 两个字符串列表和 `verification` 列表。每条验证记录包含实际命令参数数组 `command`、整数退出码 `exit_code` 和对应代码快照 `code_sha256`；完整实例见真实记录的 `verified-record.json`。手动填写的状态仅代表操作者提交的记录，不自动构成测试通过证明。

状态通过 PowerContext Runtime 的 Scope/Memory API 存在 SQLite 中；工程与任务的联合标识隔离各任务。默认目录为 `.runtime/state`，`--state-dir` 可指定新的空目录。每个完整样例运行会使用新工程标识和独立状态，不依赖旧数据库内容。

修改来源后需重新 `import`。模块拒绝未重新导入的过时快照，事务替换工程的完整当前来源，移除的规格/文件不会残留。

```bash
# 不调用模型的完整上下文、状态恢复与规格更新样例
uv run --frozen python scripts/verify_context.py
```

此样例把 limit 上限从 100 改为 50，验证旧快照被拒绝和重新导入后生效。它仅验证规格变更检索；本次 MiniMax 业务修改及固定目标测试均对应原始上限 100 的规格。`sample/reference_after/service.py` 是 2026-10-28 准备阶段的手写参考，始终作为参考标记，不计入真实模型参与证据。

普通重跑使用新的输出目录即可从相同初始数据和空状态开始。原工程资料始终可从未被脚本修改的 `sample/project/` 重新导入。

## 适用范围

面向显式声明来源的小型工程，使用 SQL 关键词匹配与确定性排序，没有 embedding 或性能提升承诺。每文件最多 128 KiB，每类最多选取 8 条，完整 JSON 默认为 64000 bytes；缺少必要类别或超出预算时明确失败，不静默截断。中文查询需要匹配来源中的词组。

真实模型流程目前针对本题工单样例，只接收一个 `service.py` 的完整内容；生成代码执行前进行纯 Python 子集检查，支持有限字符串片段循环。这不是通用代码沙箱或任意工程自动修改系统。后续更复杂工程需扩展适配和隔离执行方式。架构与技术分工见 `TECHNICAL_NOTE.md`，题面映射见 `ACCEPTANCE.md`。
