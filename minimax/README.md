# 规有所依 —— 面向软件持续演进的 SDD 上下文管理系统

> MiniMax × OceanBase 生态赛题作品。上下文模块 `sddctx` 用 **seekdb** 存放并检索工程资料，
> 用 **PowerContext** 保存并复用任务状态，用 **MiniMax** 完成实际的代码修改。

一句话说明：`sddctx` 根据一条自然语言任务描述，从 seekdb 里找出**适用的规格条目**、
**需要修改的代码**和**用于验证的测试**，连同 PowerContext 里的**任务状态**组装成开发上下文，
交给 MiniMax 完成一次真实的代码修改，并用同一组测试验证修改前后的差异。

---

## 一、目录结构

```text
minimax/
├── README.md                 本文件：运行说明
├── SUBMISSION.md             提交材料索引（按赛题"三、提交材料"逐条对应）
├── pyproject.toml            包定义（可选，便于 pip install -e .）
├── requirements.txt          运行依赖与版本
├── .env.example              环境变量示例（占位值，不含真实凭据）
├── sddctx/                   上下文模块源码
│   ├── cli.py                命令行入口（python -m sddctx）
│   ├── config.py             配置与路径
│   ├── importer.py           规格 / 源码 / 测试 → 索引条目
│   ├── store.py              seekdb 存储与混合检索（原始 SQL）
│   ├── embedder.py           确定性本地哈希向量
│   ├── context.py            开发上下文组装 + 必需来源校验
│   ├── validation.py         检索内容与当前来源、符号和行号核对
│   ├── memory.py             PowerContext 客户端
│   ├── minimax_client.py     MiniMax Messages / Chat Completions 客户端
│   ├── patcher.py            补丁解析、落地与 diff 生成
│   ├── prompts.py            投喂给 MiniMax 的系统提示词
│   └── evidence.py           JSONL 证据日志
├── business/                 业务工程：orderhub 订单履约服务（本次修改对象）
│   ├── specs/                SDD 规格（规格条目的来源）
│   ├── src/orderhub/         业务源码
│   ├── tests/                目标功能测试 + 相关回归测试
│   └── data/seed_orders.json 种子数据
├── examples/                 验证样例的输入与必需来源清单
├── scripts/
│   ├── run_validation.sh      一键复现全流程
│   ├── build_call_record.py   从真实调用记录派生回放源
│   ├── build_task_state.py    从实际步骤日志生成最终任务状态
│   ├── verify_submission.py   六项验收项自动自查
│   └── check_docs_consistency.py  文档与证据的一致性检查
└── evidence/                 实际运行产生的证据（见 evidence/README.md）
```

## 二、依赖与版本

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.12.15 | 运行环境（要求 ≥ 3.11） |
| `pylibseekdb` | 1.4.0.post1 | seekdb 嵌入式运行时，本模块用它直接执行 SQL |
| `pyseekdb` | 1.4.0.post1 | seekdb 官方 SDK（本模块未强依赖，用于核对版本） |
| `pytest` | 9.1.1 | 业务工程测试 |
| PowerContext | 1.4.x（HTTP 接口） | 任务状态的保存与复用 |

安装：

```bash
pip install -r requirements.txt
```

> `pylibseekdb` 只提供 Linux x86_64/aarch64 与 macOS arm64 的 wheel；
> Windows 请在 WSL2 里运行（本项目的验证记录即在 WSL2 / Ubuntu-20.04 上产生）。

## 三、准备 PowerContext

PowerContext 负责"保存任务进展并复用"，必须先把它跑起来。

```bash
# 方式 A：从 PyPI 安装并启动（1.4.1）
uv tool install --force "powercontext[cli,server]==1.4.1"
mkdir -p powercontext-config && cd powercontext-config
powercontext config init --language en --output .env
powercontext config validate --env-file .env
powercontext server run --env-file .env        # 保持该终端运行

# 方式 B：从源码安装
git clone https://github.com/oceanbase/powercontext.git
cd powercontext && pip install -e ".[cli,server]" && powercontext server run
```

### 端口必须与本模块对齐（重要）

`powercontext config init` 是交互式向导，**默认端口是 8000**；本模块默认连
**18880**。两者不一致时，脚本的第 04 / 07 / 08 / 09 步（任务状态写入与复用）会连不上。

做法二选一：

```bash
# 做法 1：把服务端口改成 18880 —— 编辑上面生成的 .env
#   POWERCONTEXT_SERVER_HTTP_HOST=127.0.0.1
#   POWERCONTEXT_SERVER_HTTP_PORT=18880
#   然后 powercontext server run --env-file .env

# 做法 2：让模块连到服务实际在用的端口
export POWERCONTEXT_URL="http://127.0.0.1:8000"
# 或者只导出端口号，脚本会据此拼出地址
export POWERCONTEXT_SERVER_HTTP_PORT=8000
```

启动后确认（地址要和上面一致）：

```bash
curl -s http://127.0.0.1:18880/health/ready     # 期望 200
```

`scripts/run_validation.sh` 启动时会先探测这个地址，连不上就在终端打出一段
带修复方法的警告，并让状态相关步骤照常跑完（在步骤汇总里能看出失败）。

Basic memory 模式即可：显式保存与召回不需要任何模型 API。

## 四、配置 MiniMax

MiniMax 负责本次任务的代码生成。两种使用方式：

**方式 A：真实 API 调用（本次作品采用的方式）**

```bash
export MINIMAX_BASE_URL="https://api.minimaxi.com/anthropic/v1"   # 按你的账号文档填写
export MINIMAX_API_KEY="<你的 API Key>"
export MINIMAX_MODEL="MiniMax-M3"                                # 本次实测使用的模型
export MINIMAX_API_STYLE="anthropic"   # anthropic -> POST {base}/messages
                                         # openai    -> POST {base}/chat/completions
```

**方式 B：回放已保存的模型响应（无 Key 时离线复现）**

仓库里已经保存了本次任务的完整调用记录
`evidence/minimax/minimax-call-T-001.json`（含服务端地址、服务端原始报文、
投喂给模型的完整上下文、模型原始输出，以及"生成→验证→修正"的多轮过程）
和 `evidence/minimax/rounds-T-001.json`、逐轮的 `minimax-T-001-round<N>-*.json`。
`scripts/run_validation.sh` 在检测不到 Key 时会自动走这条路：

1. 用 `scripts/build_call_record.py --source` 从上面那份真实调用记录派生**回放源**
   （真实调用的 url / 服务端原始报文 / token 用量原样保留，只把 `request.user`
   换成本次实际组装出来的上下文）；
2. `sddctx patch --replay` 落地这份响应，产出 `.replay` 后缀的产物。

**回放不会覆盖任何真实调用的证据**：canonical 调用记录、逐轮记录、模型原始输出
在回放运行后逐字节不变。落地出的 diff 与真实调用完全一致，
`scripts/verify_submission.py` 依然是 6/6 通过。

配置项的完整说明见 `sddctx/config.py` 的模块文档字符串；`.env.example` 是占位示例，
**仓库里不含任何真实凭据**。

### 生成→验证→修正的多轮闭环

`sddctx patch` 支持把验证结果回灌给模型，让模型自己改到通过为止：

```bash
python -m sddctx patch \
  --task "<任务描述>" --task-id T-001 --apply \
  --verify-cmd "python -m pytest tests -q" --max-rounds 3
```

流程是：**组装上下文 → 调用 MiniMax → 落地补丁 → 跑验证命令 → 未通过就把失败输出回灌，
并把改过的代码重新导入 seekdb（下一次模型看到的是改过之后的代码）→ 再改一轮**。
每轮的模型响应、token 用量、验证命令与退出码都记在
`evidence/minimax/rounds-T-001.json` 里。

> 本次任务实际就是靠这个闭环收敛的：第 1 轮 MiniMax 把 `order.channel` 当成枚举用了
> `order.channel.value`，5 条目标功能测试报 `AttributeError`；把失败输出回灌后，
> 第 2 轮改对了，20 条测试全部通过。

## 五、调用入口与输入输出

统一入口：

```bash
cd minimax
python -m sddctx <子命令> [选项]
```

| 子命令 | 作用 | 主要输入 | 主要输出 |
| --- | --- | --- | --- |
| `import` | 把业务工程资料导入 seekdb 索引 | `--project-root` | 条目数、按类型统计、规格编号清单 |
| `context` | 组装开发上下文 | `--task`（必填）、`--task-id`、`--require` | JSON / Markdown 上下文，含来源、文件、行号、命中方式 |
| `state save` | 把任务状态写入 PowerContext | `--file`（状态 JSON） | `scope_id` 与写入记录 |
| `state show` | 读取任务状态 | `--task-id` | 任务状态 JSON（已完成 / 待办 / 验证结果） |
| `state list` | 列出全部任务状态 | 无 | 状态数组 |
| `patch` | 组装上下文并调用 MiniMax 生成补丁 | `--task`、`--task-id`、`--apply`、`--verify-cmd`、`--max-rounds`、`--replay` | 模型调用记录、每轮验证结果、落地文件列表、diff 路径 |
| `apply` | 落地一份已保存的模型响应 | `--response` | 逐文件 diff |
| `status` | 查看三方状态 | 无 | seekdb / PowerContext / MiniMax 状态 |
| `sql` | 对索引执行只读查询 | 一条 SELECT | 结果行 |
| `reset` | 清空本地索引与 scope 缓存 | 无 | — |

退出码：`0` 成功，`1` 运行或最终验证失败，`3` `--require` 指定的必需来源未出现在上下文中。

`patch` 和 `apply` 落地文件后立即更新 seekdb 索引；验证成功、失败及未指定验证命令
三种路径均会同步。`context` 输出前逐条核对规格、代码、测试的内容与代码行号。
手动修改来源后必须重新 `import`，否则返回 1，并说明过时来源，不输出旧上下文。

示例：

```bash
python -m sddctx import
python -m sddctx context \
  --task "订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。" \
  --task-id T-001 \
  --require examples/required_sources.json \
  --out evidence/context/context-T-001.json \
  --md-out evidence/context/context-T-001.md
```

## 六、一键复现

```bash
cd minimax
bash scripts/run_validation.sh
```

脚本按顺序完成赛题要求的全流程，并把**每一步的命令、输出、退出码**写进 `evidence/logs/`：

> 仓库里保存的是**修改后**的业务工程（本次功能已实现）。
> 脚本启动时会先把 `business/src/` 恢复到 `evidence/snapshots/before/src/`，
> 让流程从"目标行为未实现"的状态起跑——否则"修改前失败"这一步就无法复现。
> 跑完之后业务工程又回到修改后的状态，与仓库提交内容一致。

第 05 步有两条路径，取决于有没有配 MiniMax API Key：

| 条件 | 路径 | 产出 |
| --- | --- | --- |
| 有 `MINIMAX_API_KEY` | **真实 API 调用**（带验证回灌的多轮修正） | `minimax-call-T-001.json`、`rounds-T-001.json`、逐轮记录 |
| 没有 Key | **回放**已保存的真实调用记录 | `.replay` 后缀的产物；真实调用的证据原样保留 |

两条路径落地出的 diff 一致，第 14 步的自查都是 6/6 通过。

| 步骤 | 内容 | 期望退出码 |
| --- | --- | --- |
| 00 | 采集环境信息 | 0 |
| 01 | 导入工程资料到 seekdb | 0 |
| 02 | 组装上下文并校验必需来源 | 0 |
| 03 | **修改前**跑目标功能测试 | **1**（因目标行为未实现而失败） |
| 03b | **修改前**跑相关回归测试 | 0 |
| 04a | 确认任务状态为空 | 0 |
| 04 | 写入初始任务状态到 PowerContext | 0 |
| 05 | 用 MiniMax 的输出落地代码修改 | 0 |
| 06 | **修改后**跑目标功能测试 | 0 |
| 06b | **修改后**跑相关回归测试 | 0 |
| 06c | 根据实际步骤日志生成任务状态 | 0 |
| 07 | 把验证结果写回任务状态 | 0 |
| 08 | **重启模块后**读取任务状态 | 0 |
| 09 | 复用已保存状态重新组装上下文 | 0 |
| 10 | 替换为更新后的规格并重新导入 | 0 |
| 11 | 用更新后的规格组装上下文并校验 | 0 |
| 12 | 还原规格并重新导入 | 0 |
| 13 | 模块状态自检 | 0 |
| 14 | 验收项自查（六项必做项逐条核对） | 0 |

脚本共 19 步，不会因单步失败而中断，最后统一打印"与期望不符的步骤数"；
有任何步骤不符时返回 1。最终状态中的测试命令、退出码和结果来自本轮日志，
验证失败会记录为待办，不沿用示例 JSON 中的成功声明。

自查逐条校验初始、状态恢复、规格更新三阶段的来源内容，并核对模型输出、前后源码、
diff 和测试文件的一致性。离线自查用于复核交付材料，正式分数以平台评审为准。

测试日志（03 / 03b / 06 / 06b）的日志头里还记了**对应代码版本**：
参与修改的源码与测试文件的 SHA256，以及修改前快照目录，
评审可以据此确认日志对应的到底是哪一份代码。

### 文档与证据的一致性

文档里引用的每个实测值（token 用量、上下文字符数、规格得分、Scope id……）都由
`scripts/check_docs_consistency.py` 逐条对着 `evidence/` 核对：

```bash
python scripts/check_docs_consistency.py     # 退出码 0 = 完全一致
```

重跑流程后如果证据变了、文档没跟上，这个脚本会立刻把差在哪一条指出来。

## 七、单独运行测试

业务测试与本次修复的回归测试：

```bash
python -m pytest -q
RUN_SDDCTX_INTEGRATION=1 python -m pytest -q
```

第二条命令还运行真实嵌入式 seekdb CLI 测试，覆盖补丁成功/失败、未配置验证命令、
独立 `apply` 后的索引同步、手动修改后的过时来源拒绝。均回放已保存响应，无需模型 Key。

```bash
cd business
python -m pytest tests/test_order_filters_target.py -v          # 目标功能测试
python -m pytest tests/test_order_repository_regression.py \
                 tests/test_order_service_regression.py -v       # 相关回归测试
```

## 八、已知限制

1. `pylibseekdb` 暂无 Windows wheel，Windows 环境需在 WSL2 内运行。
2. 本地哈希向量不是语义向量，检索以全文索引（IK 分词）为主、向量为辅；
   换成真实 embedding 服务只需替换 `sddctx/embedder.py`。
3. `patch` 依赖 MiniMax 的 `/messages` 或 `/chat/completions` 协议，
   不同部署的基地址不同，需要按自己的 MiniMax 账号文档填写 `MINIMAX_BASE_URL`
   （本次实测可用：`https://api.minimaxi.com/anthropic/v1`，模型 `MiniMax-M3`）。
4. 规格条目里的"相关符号 / 相关测试"是人工维护的关联关系，模块只做精确回查，
   不做符号级的自动推导。
5. 任务状态保存在 PowerContext 的 Memory 里，Scope 数量会随运行次数增长；
   `sddctx reset` 只清本地缓存，不删除远端 Scope。
6. 本仓库展示的是**一次**开发任务（T-001）的完整闭环，模块本身与任务数量无关。
7. 上下文里的"补充候选"条目数依赖 seekdb 的 HNSW **近似**排序，不同构建版本
   可能相差 1 条（如代码条目 8 或 9 条）。这不影响判定：`--require` 指定的
   必需来源在任何环境下都命中，规格与测试条目的数量则完全稳定。
   文档里出现的条数都是**本次运行的实测值**，不是硬性期望。

## 九、相关文档

| 文档 | 对应赛题要求 |
| --- | --- |
| `docs/TECH_DESIGN.md` | 一页技术说明：模块结构、上下文选择方式、三项技术的分工 |
| `docs/VALIDATION_SAMPLE.md` | 验证样例：任务描述、有效规格、初始数据、操作步骤、预期结果、重置方法 |
| `docs/TECH_USAGE_LOG.md` | 技术使用记录：MiniMax 开发记录、数据库查询记录、PowerContext 状态写入与复用记录 |
| `evidence/README.md` | 证据目录索引：每一份日志、上下文、快照、diff 分别证明什么 |
| `SUBMISSION.md` | 提交材料索引与验收项自查 |
