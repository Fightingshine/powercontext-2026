# 技术使用记录

本文件按赛题要求，分别记录 **MiniMax 开发记录**、**数据库查询记录**、
**PowerContext 状态写入与复用记录**。每条记录都指向 `evidence/` 下的原始产物。

运行环境：WSL2 / Ubuntu-20.04 · Python 3.12.15 · `pylibseekdb` 1.4.0.post1 ·
`pyseekdb` 1.4.0.post1 · `pytest` 9.1.1 · PowerContext HTTP 接口 1.4.x。
全部产物由 `bash scripts/run_validation.sh` 一次跑出。

---

## 一、MiniMax 开发记录

### 1.1 本次任务

| 项 | 内容 |
| --- | --- |
| 任务编号 | T-001 |
| 任务描述 | 订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。 |
| 要改的符号 | `OrderRepository.list_orders`（`business/src/orderhub/repository.py`） |
| 要满足的规格 | SPEC-Q-003、SPEC-Q-004、SPEC-Q-005（并保持 SPEC-Q-001、SPEC-Q-002） |
| 验证方式 | `tests/test_order_filters_target.py`（6 条目标功能测试）+ 14 条相关回归测试 |

### 1.2 提供的上下文（投喂给模型的完整输入）

上下文由 `sddctx context` / `sddctx patch` 组装，**逐字保存**在三处：

| 文件 | 内容 | 长度 |
| --- | --- | --- |
| `evidence/context/context-T-001.md` | **第 02 步**组装的上下文（此时该任务在 PowerContext 里还没有记录，状态章节为"暂无该任务的状态记录"） | 9275 字符 |
| `evidence/minimax/minimax-T-001-round1-*.json` → `request.user` | **第 1 轮**投喂给模型的提示词（`sddctx patch` 重新组装的上下文，已包含第 04 步写入的任务状态） | 9985 字符 |
| `evidence/minimax/minimax-call-T-001.json` → `request.user` | **第 2 轮**（最终轮）投喂给模型的提示词 = 第 1 轮的上下文 + 第 1 轮验证失败输出的回灌 | 16426 字符 |

> 注意：canonical 调用记录里的 `request.user` 是**最终一轮**的提示词，
> 它**不等于** `context-T-001.md`——后者只是流程第 02 步的那一次组装。
> 三者的差别就是状态章节与失败回灌，逐字内容都在上面列出的文件里。

`request.system` 是系统提示词，与 `sddctx/prompts.py` 的 `SYSTEM_PROMPT` 同一份文本。

上下文里包含四部分：

1. **适用的规格条目**：`SPEC-Q-001` ~ `SPEC-Q-005`，每条带规则原文、来源文件、
   相关符号与相关测试；
2. **需要修改的代码**：`src/orderhub/repository.py` 第 23–47 行
   （`OrderRepository.list_orders`）、同文件的其余定义与模块头部
   （`<module>` 条目含 docstring 与 import），以及 `src/orderhub/models.py` 里的
   `Channel` 类型与模块头部；
3. **用于验证的测试**：`tests/test_order_filters_target.py` 的 6 个用例、
   `tests/test_order_repository_regression.py` 的 7 个回归用例；
4. **任务状态**：来自 PowerContext 的已完成事项、待办事项与已有验证结果
   （第 02 步时为空，第 1 轮起带上刚写入的状态）。

本次组装出的规模：**规格 5 条 / 代码 9 条 / 测试 15 条**（实测值，见下方说明）。

上下文里的每一段都带**来源路径、行号和命中方式**，模型据此知道"改哪个文件、满足哪条规格、
用哪个测试验收"。命中方式例如：

| 条目 | 命中方式 |
| --- | --- |
| `SPEC-Q-001` | 约束同一符号的其他规格（seekdb 按『相关符号』精确查询） |
| `SPEC-Q-002` ~ `SPEC-Q-005` | seekdb 混合检索（全文 IK + 向量 HNSW，RRF 合并） |
| `OrderRepository.list_orders` | 规格条目声明的『相关符号』 |
| `<module>` / 其余类与方法 | 同文件其余定义（补齐上下文） |
| `Channel`（models.py） | 任务描述直接检索的补充候选 |
| `tests/test_order_filters_target.py` 等 | 规格条目声明的『相关测试』 |

> **关于条数的可复现性**：规格（5 条）与测试（15 条）的条数完全稳定——
> 它们由规格声明的关联关系精确回查决定。代码条目里的"补充候选"数量依赖
> seekdb HNSW 的**近似**排序，不同构建版本可能相差 1 条（例如代码 8 条或 9 条，
> 差在 `models.py` 的 `<module>` 是否越过相关性阈值）。
> 这不影响任何判定：`--require` 指定的必需来源在任何环境下都命中。
> 本文档里的条数一律是**本次运行的实测值**，不是硬性期望。

> 模块头部的 `<module>` 条目是必需的：模型输出的是**整个文件**的新内容，
> 上下文里没有文件头，模型就会把 docstring 和 import 写丢。
> 这条修复正是本模块真实跑出来的（第一版上下文缺模块头，模型重写文件时丢了 docstring）。

### 1.3 使用的接入方式与版本

| 项 | 内容 |
| --- | --- |
| 模型 | **MiniMax-M3**（MiniMax） |
| 接入方式 | **真实 MiniMax API 直连**，Anthropic 协议 |
| 请求地址 | `POST https://api.minimaxi.com/anthropic/v1/messages`（请求头 `x-api-key`） |
| 凭据来源 | 环境变量 `MINIMAX_BASE_URL` / `MINIMAX_API_KEY` / `MINIMAX_MODEL` / `MINIMAX_API_STYLE`，**仓库内不含真实 Key**，`.env.example` 全部为占位值 |
| 模块实现 | `sddctx/minimax_client.py`；同时支持 OpenAI 协议 `POST {base}/chat/completions`（请求头 `Authorization: Bearer`） |
| 完整调用记录 | `evidence/minimax/minimax-call-T-001.json`（含 `url`、`request.system`、`request.user`、`response.text`、`response.raw` 服务端原始报文、`rounds`） |
| 逐轮记录 | `evidence/minimax/rounds-T-001.json` + `evidence/minimax/minimax-T-001-round<N>-<时间戳>.json` |

服务端返回的原始报文（`response.raw`）里能看到 `id`、`type`、`model`、`content`、`usage`、
`stop_reason`、`base_resp` 等字段，是"确实打到了 MiniMax 服务"的直接证据：

```json
{
  "id": "0731567f4e1203612a2ffb3f7901c619",
  "type": "message",
  "role": "assistant",
  "model": "MiniMax-M3",
  "content": [{ "type": "text", "text": "已修正 `OrderRepository.list_orders` 的渠道比较逻辑：…" }],
  "usage": {
    "input_tokens": 4675,
    "output_tokens": 608,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 128,
    "service_tier": "standard"
  },
  "stop_reason": "end_turn",
  "base_resp": { "status_code": 0, "status_msg": "" }
}
```

> 协议可达性实测：`api.minimaxi.com`（国内站）返回 200；
> `api.minimax.io`（国际站）用同一 Key 返回 401，因此本作品使用国内站基地址。
> 评审可按 `evidence/minimax/minimax-call-T-001.json` 里的 `request` 原样重放同一份请求。

### 1.4 模型输出（原始）

本次任务走的是**"生成 → 验证 → 修正"的多轮闭环**：
第 1 轮生成的实现没有通过验证，失败输出被回灌给模型，第 2 轮修正后通过。
两轮的原始输出都完整保存在 `evidence/minimax/` 下。

#### 第 1 轮

记录：`evidence/minimax/minimax-T-001-round1-20261029-003151.json`
（用量：input 3235 / output 600 tokens）

```text
已修改 `OrderRepository.list_orders`：新增 `channel` 筛选参数，比较前去除首尾空白并转为小写；
空渠道视为未提供；渠道、状态和客户条件按 AND 组合，同时保留默认按 `created_at` 倒序。
实现符合 SPEC-Q-003、SPEC-Q-004、SPEC-Q-005，并保持 SPEC-Q-001、SPEC-Q-002 的既有行为。

<<<FILE: src/orderhub/repository.py>>>
…（被修改文件的完整新内容）
<<<END FILE>>>
```

落地后执行验证命令 `python -m pytest tests -q`，**退出码 1**：

```text
>               or order.channel.value.strip().lower() == normalized_channel
                   ^^^^^^^^^^^^^^^^^^^
E               AttributeError: 'str' object has no attribute 'value'

src/orderhub/repository.py:41: AttributeError
…
5 failed, 15 passed in 0.35s
```

模型把 `order.channel` 当成了枚举，误写成 `order.channel.value`；
而 `Order.channel` 在 `models.py` 里是 `str`。失败输出被回灌，第 2 轮模型看到
**自己改过但没验证通过的那份代码**（重新导入索引后再组装上下文），
据此改掉了这一处。

#### 第 2 轮

记录：`evidence/minimax/minimax-T-001-round2-20261029-003200.json`
（用量：input 4675 / output 608 tokens）；
最终模型输出另存为 `evidence/minimax/minimax-response-T-001.txt`：

```text
已修正 `OrderRepository.list_orders` 的渠道比较逻辑：不再假设 `order.channel` 一定是枚举并直接访问
`.value`，而是兼容实际存储的字符串值，保留渠道首尾空白清理与小写归一化、空渠道视为未筛选，
以及与状态和客户条件按 AND 组合的行为。
符合 SPEC-Q-003、SPEC-Q-004、SPEC-Q-005，并保持 SPEC-Q-001、SPEC-Q-002 的既有行为。

<<<FILE: src/orderhub/repository.py>>>
"""订单仓储：订单检索与持久化。

规格来源：``specs/SPEC-order-query.md``。
"""

from __future__ import annotations

from typing import Iterable

from .models import Order


class OrderRepository:
    """内存订单仓储，模拟订单库中的查询行为。

    当前实现覆盖 SPEC-Q-001、SPEC-Q-002、SPEC-Q-003、SPEC-Q-004、SPEC-Q-005：
    默认按创建时间倒序，支持按状态、客户与渠道筛选，多个条件按 AND 组合。
    """

    def __init__(self, orders: Iterable[Order] | None = None) -> None:
        self._orders: list[Order] = list(orders or [])

    def list_orders(
        self,
        status: str | None = None,
        customer_id: str | None = None,
        channel: str | None = None,
    ) -> list[Order]:
        """按状态、客户与渠道筛选订单，默认按创建时间倒序返回。"""
        normalized_channel = channel.strip().lower() if channel is not None else None
        if not normalized_channel:
            normalized_channel = None

        selected = [
            order
            for order in self._orders
            if (status is None or order.status == status)
            and (customer_id is None or order.customer_id == customer_id)
            and (
                normalized_channel is None
                or str(order.channel).strip().lower() == normalized_channel
            )
        ]
        selected.sort(key=lambda order: order.created_at, reverse=True)
        return selected
…
<<<END FILE>>>
```

第 2 轮验证 `python -m pytest tests -q` → **退出码 0**，`20 passed`。

逐轮汇总见 `evidence/minimax/rounds-T-001.json`：

| 轮次 | 模型 | 输入 tokens | 输出 tokens | 改动文件 | 验证退出码 | 验证结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | MiniMax-M3 | 3235 | 600 | `src/orderhub/repository.py` | **1** | 5 failed, 15 passed |
| 2 | MiniMax-M3 | 4675 | 608 | `src/orderhub/repository.py` | **0** | 20 passed |

### 1.5 修改过程

| 步骤 | 动作 | 证据 |
| --- | --- | --- |
| 1 | `sddctx import` 把 53 条资料写入 seekdb | `evidence/logs/01-seekdb-import.log` |
| 2 | `sddctx context` 组装上下文并用 `--require` 校验必需来源 | `evidence/logs/02-context.log` |
| 3 | 修改前跑测试：目标功能 6 条全失败（`TypeError`，目标行为未实现），回归 14 条通过 | `evidence/logs/03-tests-before.log`、`03b-...log` |
| 4 | 把任务状态写入 PowerContext（写入前先确认为空） | `evidence/logs/04a-state-list-before.log`、`04-state-save-initial.log` |
| 5 | 上下文投喂 MiniMax，第 1 轮生成补丁并落地 | `evidence/minimax/minimax-T-001-round1-*.json` |
| 6 | 第 1 轮验证未通过（退出码 1），失败输出回灌 + 改过的代码重新导入索引 | `evidence/logs/05-minimax-patch.log`、`evidence/minimax/rounds-T-001.json` |
| 7 | 第 2 轮生成修正补丁并落地，验证通过（退出码 0） | `evidence/minimax/minimax-T-001-round2-*.json`、`evidence/minimax/minimax-response-T-001.txt` |
| 8 | 生成"修改前 → 修改后"的统一 diff | `evidence/diffs/T-001.diff` |
| 9 | 修改后跑测试：目标功能 6 条全通过，回归 14 条全通过 | `evidence/logs/06-tests-after.log`、`06b-...log` |
| 10 | 验证结果写回任务状态 | `evidence/logs/07-state-save-final.log` |
| 11 | 新进程读回状态，并复用状态重新组装上下文 | `evidence/logs/08-state-show-after-restart.log`、`09-context-with-state.log` |
| 12 | 规格变更 → 重新导入 → 用更新内容组装上下文 | `evidence/logs/10-spec-update-import.log`、`11-spec-update-context.log` |
| 13 | 六项验收项逐条自查 | `evidence/logs/14-verify-submission.log`、`evidence/verify/verification-report.json` |

### 1.6 代码差异

`evidence/diffs/T-001.diff`（由 `sddctx patcher.py` 用 `difflib` 生成，
是"修改前 → 最终结果"的累积差异）：

```diff
--- a/src/orderhub/repository.py
+++ b/src/orderhub/repository.py
@@ -13,8 +13,8 @@
 class OrderRepository:
     """内存订单仓储，模拟订单库中的查询行为。
 
-    当前实现覆盖 SPEC-Q-001、SPEC-Q-002、SPEC-Q-005：
-    默认按创建时间倒序、支持按状态与客户筛选、多个条件按 AND 组合。
+    当前实现覆盖 SPEC-Q-001、SPEC-Q-002、SPEC-Q-003、SPEC-Q-004、SPEC-Q-005：
+    默认按创建时间倒序，支持按状态、客户与渠道筛选，多个条件按 AND 组合。
     """

     def __init__(self, orders: Iterable[Order] | None = None) -> None:
@@ -24,13 +24,22 @@
         self,
         status: str | None = None,
         customer_id: str | None = None,
+        channel: str | None = None,
     ) -> list[Order]:
-        """按状态与客户筛选订单，默认按创建时间倒序返回。"""
+        """按状态、客户与渠道筛选订单，默认按创建时间倒序返回。"""
+        normalized_channel = channel.strip().lower() if channel is not None else None
+        if not normalized_channel:
+            normalized_channel = None
+
         selected = [
             order
             for order in self._orders
             if (status is None or order.status == status)
             and (customer_id is None or order.customer_id == customer_id)
+            and (
+                normalized_channel is None
+                or str(order.channel).strip().lower() == normalized_channel
+            )
         ]
         selected.sort(key=lambda order: order.created_at, reverse=True)
         return selected
```

只改了一个文件、一个类的一个公开方法。
**没有改动任何测试文件**，也没有删掉模块头部与类文档串。

修改前后快照：`evidence/snapshots/before/`、`evidence/snapshots/after/`。

---

## 二、数据库查询记录（seekdb）

### 2.1 建表与索引

```sql
CREATE DATABASE IF NOT EXISTS sddctx;

CREATE TABLE IF NOT EXISTS sdd_materials (
  id INT PRIMARY KEY AUTO_INCREMENT,
  project VARCHAR(64) NOT NULL,
  kind VARCHAR(16) NOT NULL,          -- spec / code / test
  rel_path VARCHAR(512) NOT NULL,
  symbol VARCHAR(160) NOT NULL DEFAULT '',
  spec_id VARCHAR(64) NOT NULL DEFAULT '',
  related_symbols VARCHAR(1024) NOT NULL DEFAULT '',
  related_tests VARCHAR(1024) NOT NULL DEFAULT '',
  start_line INT NOT NULL DEFAULT 0,
  end_line INT NOT NULL DEFAULT 0,
  content_hash VARCHAR(64) NOT NULL DEFAULT '',
  content TEXT NOT NULL,
  embedding VECTOR(256),
  FULLTEXT INDEX idx_sdd_fts (content) WITH PARSER ik,
  VECTOR INDEX idx_sdd_vec (embedding) WITH (DISTANCE=cosine, TYPE=hnsw, LIB=vsag)
) ORGANIZATION = HEAP
```

### 2.2 写入的资料条目

`evidence/logs/01-seekdb-import.log`：

```json
{
  "project": "orderhub",
  "written": 53,
  "by_kind": { "spec": 8, "code": 17, "test": 28 },
  "spec_ids": ["SPEC-L-001","SPEC-L-002","SPEC-L-003",
               "SPEC-Q-001","SPEC-Q-002","SPEC-Q-003","SPEC-Q-004","SPEC-Q-005"]
}
```

导入采用"先删后插"，规格或代码一旦变化，重新导入后索引里不留旧内容：

```sql
DELETE FROM sdd_materials WHERE project = 'orderhub';
```

### 2.3 组装上下文时实际执行的查询

完整 SQL 见 `evidence/logs/02-context.log`（`seekdb.query` 事件）与
`evidence/context/context-T-001.json` 的 `db.statements`。本次共执行 **13 条语句**
（含 2 条建表/建库语句），其中 11 条 SELECT。关键几条：

**(1) 全文检索（IK 分词）——找适用规格**

```sql
SELECT id, project, kind, rel_path, symbol, spec_id, related_symbols, related_tests,
       start_line, end_line, content_hash, content,
       MATCH(content) AGAINST('订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。') AS ft_score
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'spec'
  AND MATCH(content) AGAINST('订单列表查询需要支持按渠道（channel）筛选；……')
ORDER BY ft_score DESC
LIMIT 18;
```

返回的全文得分：`SPEC-Q-005` 14.97、`SPEC-Q-003` 13.58、`SPEC-Q-004` 13.44、
`SPEC-Q-002` 11.55。

**(2) 向量检索（HNSW）——同一批候选的语义一路**

```sql
SELECT id, ..., l2_distance(embedding, '[0.000000,0.000000,…]') AS vec_dist
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'spec'
ORDER BY vec_dist APPROXIMATE
LIMIT 18;
```

两路结果按 RRF（`1/(60+rank)`）合并排序，再按"最高分的一定比例"做相关性阈值筛选。
本次的向量一路排名：SPEC-Q-003 第 1、SPEC-Q-005 第 2、SPEC-Q-004 第 3、SPEC-Q-002 第 4
——与全文一路的顺序并不相同，两路互补。

**(3) 按符号精确回查——定位要改的代码**

```sql
SELECT id, ..., content
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'code'
  AND symbol IN ('OrderRepository.list_orders')
ORDER BY id;
```

**(4) 按路径精确回查——定位要跑的测试**

```sql
SELECT id, ..., content
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'test'
  AND rel_path IN ('tests/test_order_filters_target.py',
                   'tests/test_order_repository_regression.py')
ORDER BY id;
```

**(5) 按同符号扩展规格**

```sql
SELECT id, ..., content
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'spec'
ORDER BY id;
```

取回项目全部规格后在 Python 侧按 `related_symbols` 求交集
（不用 `LIKE`，避免把下划线当通配符）。本次正是这一步把全文检索没命中的
`SPEC-Q-001` 补进了上下文。

**(6) 按命名约定补齐回归测试**

```sql
SELECT id, ..., content
FROM sdd_materials
WHERE project = 'orderhub' AND kind = 'test'
  AND rel_path LIKE '%test_repository_%'
ORDER BY id;
```

### 2.4 评审可自行核对

索引是一个标准 seekdb 数据库，评审可以用任意 SQL 客户端直接查：

```bash
python -m sddctx sql "SELECT kind, COUNT(*) FROM sdd_materials GROUP BY kind"
python -m sddctx sql "SELECT spec_id, related_symbols FROM sdd_materials WHERE kind='spec' ORDER BY spec_id"
```

---

## 三、PowerContext 状态写入与复用记录

### 3.1 使用的接口

| 接口 | 用途 |
| --- | --- |
| `GET /health/ready` | 探活 |
| `POST /v1/scopes` | 创建任务 Scope（`idempotency_key` 保证可重复调用） |
| `POST /v1/memory/remember` | 写入任务状态（`kind = sdd_task_state`） |
| `POST /v1/atomic-memory/list` | 列出任务状态 |
| `POST /v1/atomic-memory/search` | 在任务状态中检索 |
| `POST /v1/context/prepare` | 准备可复用的历史上下文 |

服务地址：`http://127.0.0.1:18880`（`SDDCTX_POWERCONTEXT_URL` 可改）。

### 3.2 写入记录（从空状态开始）

每次运行使用带时间戳的新 Scope（本次 `SDD 上下文管理 · orderhub · T-001 · <RUN_ID>`），
因此"从空状态开始"这一步是可验证的。

`evidence/logs/04a-state-list-before.log` —— 写入前：

```text
[sddctx] powercontext.list | 列出 0 条任务状态
[]
```

`evidence/logs/04-state-save-initial.log` —— 首次写入：

```text
[sddctx] powercontext.remember | 写入任务状态 T-001
{
  "task_id": "T-001",
  "scope_id": "scp_0y0grmstxnkgfa86w8f2vr7nyz",
  "response": {
    "changed": true,
    "records": [
      {
        "artifact": { "family": "atomic-memory", "artifact_id": "art_9beb32af43e247f2a16463db91243650", "revision": 1 },
        "kind": "sdd_task_state",
        "text": "{ \"task_id\": \"T-001\", … }",
        "state": "active",
        "state_version": 0
      }
    ]
  }
}
```

写入的任务状态内容（初始）：

```json
{
  "task_id": "T-001",
  "title": "订单列表按渠道筛选",
  "spec_refs": ["SPEC-Q-003", "SPEC-Q-004", "SPEC-Q-005"],
  "code_refs": ["src/orderhub/repository.py:OrderRepository.list_orders"],
  "test_refs": ["tests/test_order_filters_target.py", "tests/test_order_repository_regression.py"],
  "done": ["已把 orderhub 的规格、源码与测试导入 seekdb 索引",
           "已按任务描述检索出适用规格条目与相关代码、测试"],
  "todo": ["用 MiniMax 完成 OrderRepository.list_orders 的渠道筛选改造",
           "运行目标功能测试与相关回归测试",
           "把验证结果写回任务状态"],
  "validation": []
}
```

验证通过后再次写入（`evidence/logs/07-state-save-final.log`），把 `done`、`todo`、
`validation` 更新为完成后的状态。

### 3.3 重启后读取

`evidence/logs/08-state-show-after-restart.log`。该步骤由**一个全新的 Python 进程**执行，
进程内不保留上一步的任何内存状态：

```text
### 说明: 本步骤由全新的 python 进程执行，进程内不保留上一步的任何内存状态
### 命令: python -m sddctx state show --task-id T-001
---
[sddctx] powercontext.list | 读取任务状态 T-001：命中
{
  "done": [
    "已把 orderhub 的规格、源码与测试导入 seekdb 索引",
    "已按任务描述检索出适用规格条目与相关代码、测试",
    "已用 MiniMax 生成的补丁实现 SPEC-Q-003 / SPEC-Q-004 / SPEC-Q-005",
    "目标功能测试 6 条全部通过",
    "相关回归测试 14 条全部通过"
  ],
  "todo": [],
  "validation": [
    { "command": "python -m pytest tests/test_order_filters_target.py",
      "exit_code": 0, "result": "6 passed" },
    { "command": "python -m pytest tests/test_order_repository_regression.py",
      "exit_code": 0, "result": "7 passed" },
    { "command": "python -m pytest tests/test_order_service_regression.py",
      "exit_code": 0, "result": "7 passed" }
  ],
  …
}
```

### 3.4 状态被真正复用

`evidence/logs/09-context-with-state.log` 与
`evidence/context/context-T-001-with-state.md` 的第四节：

```markdown
## 四、任务状态（来自 PowerContext）

- 任务编号：T-001
- 标题：订单列表按渠道筛选
- 已完成事项：已把 orderhub 的规格、源码与测试导入 seekdb 索引；……；相关回归测试 14 条全部通过
- 待办事项：（无）
- 已有验证结果：
  - `python -m pytest tests/test_order_filters_target.py` → 退出码 0（6 passed）
  - `python -m pytest tests/test_order_repository_regression.py` → 退出码 0（7 passed）
  - `python -m pytest tests/test_order_service_regression.py` → 退出码 0（7 passed）
```

第五节还带上了 `POST /v1/context/prepare` 准备出来的历史上下文。
也就是说，重启后的新一次上下文组装确实读到了上次保存的状态，并把它带进了给模型的提示词里。

---

## 四、测试执行记录（命令 / 退出码 / 对应代码版本）

| 阶段 | 命令 | 退出码 | 结果 | 对应代码版本 |
| --- | --- | --- | --- | --- |
| 修改前 | `python -m pytest tests/test_order_filters_target.py -v` | **1** | 6 failed（`TypeError: unexpected keyword argument 'channel'`） | `evidence/snapshots/before/` |
| 修改前 | `python -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v` | 0 | 14 passed | `evidence/snapshots/before/` |
| 第 1 轮修正中 | `python -m pytest tests -q`（模块内验证） | **1** | 5 failed, 15 passed（`AttributeError: 'str' object has no attribute 'value'`） | 第 1 轮落地后 |
| 第 2 轮修正中 | `python -m pytest tests -q`（模块内验证） | 0 | 20 passed | 第 2 轮落地后 |
| 修改后 | `python -m pytest tests/test_order_filters_target.py -v` | 0 | 6 passed | `evidence/snapshots/after/` |
| 修改后 | `python -m pytest tests/test_order_repository_regression.py tests/test_order_service_regression.py -v` | 0 | 14 passed | `evidence/snapshots/after/` |

完整输出见 `evidence/logs/03-tests-before.log`、`03b-tests-before-regression.log`、
`06-tests-after.log`、`06b-tests-after-regression.log`（每个文件都含命令、完整输出与 `EXIT_CODE=`）；
模块内两轮的验证输出见 `evidence/minimax/rounds-T-001.json` 的 `verify_output_tail`。

这四份日志的**日志头**里还记了**对应代码版本**——参与修改的源码与测试文件的 SHA256
以及修改前快照目录，评审据此就能确认日志对应的到底是哪一份代码：

```text
### 步骤: 03-tests-before
### 命令: cd business && python -m pytest tests/test_order_filters_target.py -v
### 期望退出码: 1
### 时间: 2026-10-29T00:31:36+08:00
### 对应代码版本: 修改前（目标行为未实现）
###   business/src/orderhub/repository.py  sha256=303d82dbc2ceeaa2242e171eef92b40c57e361aeb0058b01761538395e18ee42
###   business/src/orderhub/models.py  sha256=ff88689129714b7f363da7565b42f0be34ade8c262d622ce456a1c1b9920ea9b
###   business/src/orderhub/service.py  sha256=b9c865b3357460d66a4b267e1725aa331e5cccca53532d9e0e425518f5c61e24
###   business/tests/test_order_filters_target.py  sha256=ccd745cde0e6074474e6df5c6f9bb4e9ad89b603f3b2444df420c395200f13df
###   快照: evidence/snapshots/before
---
```

> 目标功能测试在修改前的失败原因是 `TypeError: OrderRepository.list_orders() got an
> unexpected keyword argument 'channel'`——**目标行为未实现**，
> 不是缺依赖、无法启动之类的环境错误。

---

## 五、规格变更的验证记录

| 步骤 | 动作 | 结果 |
| --- | --- | --- |
| 1 | 用 `examples/spec-update/SPEC-order-query.updated.md` 覆盖 `business/specs/SPEC-order-query.md` | SPEC-Q-003 规则追加了"空字符串或仅含空白等价于未提供"，并新增 SPEC-Q-006 |
| 2 | `sddctx import` | 索引里旧条文被清除，新条文写入 |
| 3 | `sddctx context --require examples/required_sources_after_spec_update.json` | 退出码 0；上下文中 SPEC-Q-003 显示**更新后**的规则原文，且出现 **SPEC-Q-006** |

证据：`evidence/logs/10-spec-update-import.log`、`11-spec-update-context.log`、
`evidence/context/context-T-001-after-spec-update.md`。

对照：同一任务在规格更新前后的上下文对比如下（片段）——

```markdown
<!-- 更新前 -->
### SPEC-Q-003 订单列表按渠道筛选
- 规则：`OrderRepository.list_orders` 必须支持 `channel` 过滤参数；未提供 `channel` 时返回全部渠道的订单。

<!-- 更新后 -->
### SPEC-Q-003 订单列表按渠道筛选
- 规则：`OrderRepository.list_orders` 必须支持 `channel` 过滤参数；未提供 `channel` 时返回全部渠道的订单；当 `channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。
```

模块里没有任何写死的规格答案：规格文本、代码内容、测试内容全部来自 seekdb 索引，
规格一改、重新导入，输出随之改变。

---

## 六、验收项自查结果

`scripts/verify_submission.py` 逐条核对赛题六项必做项，
结果见 `evidence/verify/verification-report.json`（本次 **6/6 通过**）：

| 验收项 | 结论 | 关键依据 |
| --- | --- | --- |
| 能够运行 | 通过 | 17 个步骤日志全部就位，退出码与预期一致 |
| MiniMax 实际参与 | 通过 | 模型 MiniMax-M3；调用地址 `https://api.minimaxi.com/anthropic/v1/messages`；真实 API 返回报文=True；共 2 轮修正，末轮验证退出码=0 |
| 上下文正确 | 通过 | 必需规格/符号/测试缺失均为 `[]`；规格更新后新增的 SPEC-Q-006 已进入上下文 |
| 数据库实际参与 | 通过 | seekdb 索引中规格 5 / 代码 9 / 测试 15 条；上下文组装执行了 11 条 SELECT（全文 IK + 向量 HNSW） |
| 状态能够复用 | 通过 | 新进程读取任务状态命中；复用后的上下文带出已完成事项 5 条、验证结果 3 条 |
| 代码修改有效 | 通过 | 修改前 6 条因 `TypeError`（目标行为未实现）失败、非环境错误；修改后 6 条全通过；回归测试前后均 14 条通过 |
