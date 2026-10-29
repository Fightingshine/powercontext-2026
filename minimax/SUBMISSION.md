# 提交材料索引

按赛题"三、提交材料"逐条对应。所有文件都在 `minimax/` 目录下。

---

## 一、材料清单

| 赛题要求 | 交付位置 | 说明 |
| --- | --- | --- |
| **完整源码** —— 上下文模块、Agent 接入代码及运行所需的配套程序 | `sddctx/`、`business/`、`scripts/` | 见下方"源码清单" |
| **运行说明** —— 依赖版本、配置步骤、数据初始化、调用入口、测试命令及已知限制 | `README.md` | 五、调用入口与输入输出；八、已知限制 |
| **验证样例** —— 任务描述、有效规格、初始数据、操作步骤、预期结果及重置方法 | `docs/VALIDATION_SAMPLE.md` | 八个步骤，每步都写了预期输出 |
| **代码与测试** —— 修改前后代码快照、代码差异、新增功能测试、相关回归测试及运行日志 | `evidence/snapshots/`、`evidence/diffs/`、`business/tests/`、`evidence/logs/` | 见下方"代码与测试" |
| **技术使用记录** —— MiniMax 开发记录、数据库查询记录、PowerContext 状态写入与复用记录 | `docs/TECH_USAGE_LOG.md` | 三大节 + 测试执行记录 + 规格变更验证 |
| **一页技术说明** —— 模块结构、上下文选择方式和各项技术的分工 | `docs/TECH_DESIGN.md` | 六节 |
| 验收项自查（附加） | `evidence/verify/verification-report.json` | 由 `scripts/verify_submission.py` 自动生成 |
| 文档一致性自查（附加） | `scripts/check_docs_consistency.py` | 文档里引用的 23 项实测值逐条对着 `evidence/` 核对，重跑后不会悄悄过期 |
| 修复回归记录 | `evidence/verify/fix-regression-report.json`、`evidence/logs/fix-regression.log` | 30 项测试通过（含 5 项真实 seekdb CLI 用例）；旧版错误上下文的拒绝记录见 `fix-old-evidence-rejected.log` |

## 二、源码清单

```text
sddctx/
├── cli.py             命令行入口：import / context / state / patch / apply / status / sql / reset
├── config.py          配置与路径（全部可用环境变量覆盖）
├── importer.py        规格条目 / 函数方法 / 测试函数 → 索引条目
├── store.py           seekdb 存储与混合检索（pylibseekdb 原始 SQL）
├── embedder.py        确定性本地哈希向量（无外部模型依赖）
├── context.py         开发上下文组装 + 必需来源校验
├── memory.py          PowerContext 客户端
├── minimax_client.py  MiniMax Messages / Chat Completions 客户端
├── patcher.py         补丁解析、落地与 diff 生成
├── prompts.py         投喂给 MiniMax 的系统提示词
└── evidence.py        JSONL 证据日志

business/              orderhub 订单履约业务工程（本次修改对象）
├── specs/             SDD 规格（8 条）
├── src/orderhub/      业务源码（models / repository / service）
├── tests/             目标功能测试（6）+ 回归测试（14）
└── data/              种子订单

scripts/
├── run_validation.sh           一键复现全流程（19 个步骤）
├── build_task_state.py         从实际步骤日志生成最终状态
├── build_call_record.py        从真实调用记录派生回放源（无 Key 时的回放路径）
├── verify_submission.py        六项验收项自动自查
└── check_docs_consistency.py   文档与证据一致性检查（23 项实测值逐条核对）
```

## 三、代码与测试

| 材料 | 位置 |
| --- | --- |
| 修改前代码快照 | `evidence/snapshots/before/`（`src/`、`specs/`、`tests/`） |
| 修改后代码快照 | `evidence/snapshots/after/`（`src/`、`specs/`、`tests/`） |
| 代码差异 | `evidence/diffs/T-001.diff` |
| 新增功能测试 | `business/tests/test_order_filters_target.py`（6 条） |
| 相关回归测试 | `business/tests/test_order_repository_regression.py`（7 条）<br>`business/tests/test_order_service_regression.py`（7 条） |
| 测试运行日志 | `evidence/logs/03-tests-before.log`（6 failed，退出码 1）<br>`evidence/logs/03b-tests-before-regression.log`（14 passed，退出码 0）<br>`evidence/logs/06-tests-after.log`（6 passed，退出码 0）<br>`evidence/logs/06b-tests-after-regression.log`（14 passed，退出码 0） |

业务测试集在修改前后**完全一致**。修复分支另外在 `tests/` 增加模块回归测试，
没有改动 `business/tests/` 中的目标及兼容性断言。

这四份测试日志的头部都记了**对应代码版本**（参与修改的源码与测试文件的 SHA256
以及修改前快照目录），评审可以据此确认日志对应的是哪一份代码。

## 四、必做验收项自查

由 `python scripts/verify_submission.py` 生成，`evidence/verify/verification-report.json`：

| 验收项 | 结论 | 关键依据 |
| --- | --- | --- |
| 能够运行 | 通过 | 19 个步骤全部完成，退出码与预期一致；`evidence/logs/` |
| MiniMax 实际参与 | 通过 | **真实 API 调用**：`evidence/minimax/minimax-call-T-001.json`（含服务端地址、服务端原始报文、投喂上下文与模型原始输出）、`evidence/minimax/rounds-T-001.json`（2 轮修正）、`evidence/diffs/T-001.diff` |
| 上下文正确 | 通过 | 初始、状态恢复、规格更新三阶段的必要来源、内容及代码行号与对应快照一致；恢复后的代码为最终版本 |
| 数据库实际参与 | 通过 | `evidence/logs/02-context.log` 记录 11 条真实 SELECT（全文 IK + 向量 HNSW）；本次上下文取用规格 5 / 代码 8 / 测试 15 条（补充候选条数随 HNSW 近似排序可能 ±1，必需来源恒中） |
| 状态能够复用 | 通过 | `evidence/logs/08-state-show-after-restart.log`（新进程读回）、`evidence/context/context-T-001-with-state.json`（状态进入下一次上下文） |
| 代码修改有效 | 通过 | 修改前 6 条因 `TypeError`（目标行为未实现）失败、非环境错误；修改后 6 条全通过；回归测试前后均 14 条通过 |

## 五、三项技术的接入方式与版本

| 技术 | 接入方式 | 版本 | 承担的作用 |
| --- | --- | --- | --- |
| seekdb | Python 绑定 `pylibseekdb`，直接执行 SQL（嵌入式运行时，不监听端口） | 1.4.0.post1 | 存放工程资料并提供混合检索；查询结果用于构造任务上下文 |
| PowerContext | HTTP API（`/v1/scopes`、`/v1/memory/remember`、`/v1/atomic-memory/list`、`/v1/context/prepare`） | 1.4.x | 保存任务进展与验证结果，并在后续运行中读取使用 |
| MiniMax | **真实 API 直连**：Anthropic 协议 `POST https://api.minimaxi.com/anthropic/v1/messages`（请求头 `x-api-key`）；模块同时支持 OpenAI 协议 `/chat/completions` | MiniMax-M3 | 参与本次任务的代码生成与修改；配合 `--verify-cmd` 走"生成→验证→修正"多轮闭环 |

## 六、复现方式

```bash
cd minimax
pip install -r requirements.txt
# 另起一个终端启动 PowerContext（注意端口要和模块一致）：
#   powercontext config init --language en --output .env
#   # 编辑 .env：POWERCONTEXT_SERVER_HTTP_PORT=18880   （官方默认是 8000）
#   powercontext server run --env-file .env
bash scripts/run_validation.sh
```

脚本会打印每一步的命令与退出码，并把完整产物写入 `evidence/`；
测试日志的头部还记了**对应代码版本**（相关源码与测试文件的 SHA256）。

有 `MINIMAX_API_KEY` 时走**真实 API 调用**；没有 Key 时自动回放已保存的真实调用记录，
两条路径落地出的 diff 一致、`scripts/verify_submission.py` 都是 6/6 通过。
**回放不会覆盖任何真实调用的证据**：canonical 调用记录、逐轮记录、模型原始输出
在回放运行后逐字节不变，回放产物一律写成 `.replay` 后缀。

## 七、凭据与来源说明

* 仓库内**不含任何真实凭据**：`.env.example` 全部为占位值，`.env` 已在 `.gitignore` 中；
  `requirements.txt`、`docs/` 中出现的地址与 Key 均为示例。
* MiniMax 的**真实调用**记录（服务端地址、服务端原始报文、投喂输入、模型输出）见
  `docs/TECH_USAGE_LOG.md` 1.3 节与 `evidence/minimax/minimax-call-T-001.json`。
* 业务工程 `business/` 为本作品为本次赛题编写的最小业务工程，
  不复用第三方代码或数据；种子订单为虚构数据。
* 未提交模型私有思维链；`evidence/minimax/` 里保存的是模型的完整输出与投喂输入。
