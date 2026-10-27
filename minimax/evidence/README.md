# 证据目录

这里放的是**真实运行产生的产物**，不是手写的说明。每一份都能对应到赛题的验收项。
全部由 `bash scripts/run_validation.sh` 一次跑出，可重复生成。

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
| `05-minimax-patch.log` | 真实调用 MiniMax、多轮修正、落地补丁并生成 diff | 0 |
| `06-tests-after.log` | 修改后的目标功能测试：6 passed | 0 |
| `06b-tests-after-regression.log` | 修改后的相关回归测试：14 passed | 0 |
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

> 无 API Key、走回放路径时，脚本会额外产出 `05-minimax-record-build.log`
> （用本次上下文重建调用记录）；本次提交用的是**真实 API 调用**，因此该文件不存在。

## context/ —— 开发上下文

| 文件 | 内容 |
| --- | --- |
| `context-T-001.json` | 结构化上下文：规格、代码、测试、任务状态、全部 SQL |
| `context-T-001.md` | 投喂给 MiniMax 的 Markdown 原文 |
| `context-T-001-with-state.json` / `.md` | 复用 PowerContext 状态后的上下文 |
| `context-T-001-after-spec-update.json` / `.md` | 规格更新并重新导入后的上下文 |

## minimax/ —— MiniMax 调用记录

| 文件 | 内容 |
| --- | --- |
| `minimax-call-T-001.json` | **统一调用记录**：`url`（真实服务端地址）、`model`、`api_style`、`request.system`、`request.user`（投喂的上下文）、`response.text`（模型原始输出）、`response.raw`（服务端原始报文）、`response.usage`、`rounds`（多轮过程） |
| `minimax-response-T-001.txt` | 最终一轮的模型原始输出（纯文本） |
| `rounds-T-001.json` | 逐轮汇总：每轮的模型、token 用量、改动文件、验证命令、验证退出码与失败输出 |
| `minimax-T-001-round<N>-<时间戳>.json` | 每一轮单独的完整调用记录（请求 + 响应） |

本次运行共 2 轮：第 1 轮验证退出码 1（`AttributeError`），回灌失败输出后第 2 轮退出码 0（20 passed）。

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
