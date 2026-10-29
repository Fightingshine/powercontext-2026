# 证据目录

这里放的是**真实运行产生的产物**，不是手写的说明。每一份都能对应到赛题的验收项。
当前步骤日志、上下文、状态与验证报告由修复分支的 `bash scripts/run_validation.sh`
回放复验生成；`minimax/` 下原始真实 API 开发记录原样保留，未重新调用模型。

```text
evidence/
├── logs/        每一步的命令、完整输出与退出码
├── context/     组装出来的开发上下文（JSON + Markdown）
├── minimax/     MiniMax 调用记录与模型原始输出
├── diffs/       代码差异
├── snapshots/   修改前 / 修改后的代码快照
├── state/       写入 PowerContext 的任务状态
└── verify/      验收项自查表
```

## logs/ —— 步骤日志

| 文件 | 内容 | 退出码 |
| --- | --- | --- |
| `00-environment.log` | Python / pylibseekdb / pyseekdb / pytest 版本 | 0 |
| `01-seekdb-import.log` | 导入 53 条资料条目（spec 8 / code 17 / test 28） | 0 |
| `02-context.log` | 组装上下文；**逐条记录本次用到的 SQL** | 0 |
| `03-tests-before.log` | 修改前的目标功能测试：**6 failed**（`TypeError`） | **1** |
| `03b-tests-before-regression.log` | 修改前的相关回归测试：14 passed | 0 |
| `04a-state-list-before.log` | 写入前的任务状态列表：`[]`（空状态） | 0 |
| `04-state-save-initial.log` | 写入初始任务状态到 PowerContext | 0 |
| `05-minimax-patch.log` | 回放原始 MiniMax 最终响应，落地补丁、同步索引并生成 diff | 0 |
| `06-tests-after.log` | 修改后的目标功能测试：6 passed | 0 |
| `06b-tests-after-regression.log` | 修改后的相关回归测试：14 passed | 0 |
| `06c-build-final-state.log` | 根据实际命令、退出码、结果生成最终状态 | 0 |
| `07-state-save-final.log` | 把验证结果写回任务状态 | 0 |
| `08-state-show-after-restart.log` | **新进程**读回任务状态 | 0 |
| `09-context-with-state.log` | 复用已保存状态重新组装上下文 | 0 |
| `10-spec-update-import.log` | 替换为更新后的规格并重新导入 | 0 |
| `11-spec-update-context.log` | 用更新后的规格组装上下文并校验 | 0 |
| `12-spec-restore-import.log` | 还原规格并重新导入 | 0 |
| `13-status.log` | seekdb / PowerContext / MiniMax 三方状态 | 0 |
| `14-verify-submission.log` | 六项验收项自查 | 0 |
| `sddctx-*.jsonl` | 模块的结构化事件日志（每行一个 JSON） | — |

每个 `.log` 开头是命令与时间，结尾是 `EXIT_CODE=<码>`。
测试日志（03 / 03b / 06 / 06b）的头部还多一段 **"对应代码版本"**——
参与修改的源码与测试文件的 SHA256，以及修改前快照目录，
用来确认这份日志对应的到底是哪一份代码。

> 无 API Key、走回放路径时，脚本会额外产出 `05-minimax-record-build.log`
> （从 canonical 调用记录派生回放源）；修复分支本次复验走回放，因此该文件存在。

## context/ —— 开发上下文

| 文件 | 内容 |
| --- | --- |
| `context-T-001.json` | 结构化上下文：规格、代码、测试、任务状态、全部 SQL |
| `context-T-001.md` | 流程第 02 步组装出的上下文 Markdown（此时尚无任务状态记录） |
| `context-T-001-with-state.json` / `.md` | 复用 PowerContext 状态后的上下文 |
| `context-T-001-after-spec-update.json` / `.md` | 规格更新并重新导入后的上下文 |

## minimax/ —— MiniMax 调用记录

| 文件 | 内容 |
| --- | --- |
| `minimax-call-T-001.json` | **统一调用记录**：`url`（真实服务端地址）、`model`、`api_style`、`request.system`、`request.user`（**最终一轮**投喂的提示词）、`response.text`（模型原始输出）、`response.raw`（服务端原始报文）、`response.usage`、`rounds`（多轮过程） |
| `minimax-response-T-001.txt` | 最终一轮的模型原始输出（纯文本） |
| `rounds-T-001.json` | 逐轮汇总：每轮的模型、token 用量、改动文件、验证命令、验证退出码与失败输出 |
| `minimax-T-001-round<N>-<时间戳>.json` | 每一轮单独的完整调用记录（请求 + 响应） |

原始真实调用共 2 轮：第 1 轮验证退出码 1（`AttributeError`），回灌失败输出后第 2 轮退出码 0（20 passed）。

> 当前 `context-T-001.md` 是修复后的回放复验上下文；真实调用的第 1 轮提示词
> （9985 字符）与最终轮提示词（16426 字符）保存在原始 JSON 中。
> 它们来自不同运行，完整对应关系见 `docs/TECH_USAGE_LOG.md`。

### 回放模式（无 API Key）产生的产物

评审在没有 Key 的环境里跑 `scripts/run_validation.sh` 时，脚本会走回放路径，
产物一律带 `.replay` 后缀：

| 文件 | 内容 |
| --- | --- |
| `minimax-replay-T-001.json` | 回放源：从 canonical 记录派生，真实调用的 url / 服务端原始报文 / token 用量原样保留 |
| `minimax-call-T-001.replay.json` | 回放运行产出的统一调用记录 |
| `rounds-T-001.replay.json` | 回放运行的逐轮汇总 |
| `minimax-response-T-001.replay.txt` | 回放使用的模型输出 |

**回放不会覆盖任何真实调用的证据**：`minimax-call-T-001.json`、`rounds-T-001.json`、
`minimax-response-T-001.txt` 与逐轮记录在回放运行后逐字节不变。

## diffs/ 与 snapshots/

| 文件 | 内容 |
| --- | --- |
| `diffs/T-001.diff` | 本次代码修改的统一 diff（修改前 → 最终结果） |
| `snapshots/before/` | 修改前的 `src/`、`specs/`、`tests/` |
| `snapshots/after/` | 修改后的 `src/`、`specs/`、`tests/` |

## state/

| 文件 | 内容 |
| --- | --- |
| `task-state-T-001-initial.json` | 写入 PowerContext 的初始任务状态 |
| `task-state-T-001-final.json` | 写入 PowerContext 的最终任务状态（含验证结果） |

## verify/

`verification-report.json` —— 赛题六项必做验收项的逐条自查，附对应证据文件。
